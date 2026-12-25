//! 控制指令的下发、响应与操作记录
use crate::rig::*;

/// 比较两段 JSON，数值 1 与 1.0 视为相等
fn same(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Number(a), Value::Number(b)) => a.as_f64() == b.as_f64(),
        (Value::Array(a), Value::Array(b)) => a.len() == b.len() && a.iter().zip(b).all(|(a, b)| same(a, b)),
        (Value::Object(a), Value::Object(b)) => a.len() == b.len() && a.iter().all(|(k, v)| b.get(k).is_some_and(|w| same(v, w))),
        _ => a == b,
    }
}

#[tokio::test]
async fn commands_are_forwarded_and_matched_to_replies() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    let mut s = page(&url, &r, "1").await;
    r.run(5, 5, |_| {});
    let all = [
        json!({"type": "plan", "plan": [[0, 12.5, 84], [480, 18, 80]]}),
        json!({"type": "device", "zone": 2, "device": "heat", "value": 0.5}),
        json!({"type": "device", "zone": 2, "device": "co2", "value": 1, "minutes": 30}),
        json!({"type": "device", "zone": 4, "device": "window", "value": null}),
        json!({"type": "auto"}),
        json!({"type": "car", "zone": 3}),
    ];
    for (id, c) in (1..).zip(all) {
        assert_eq!(r.post("/api/commands", c.clone()).await, (200, json!({"id": id})));
        let (topic, mut sent) = r.sent().remove(0);
        assert_eq!((topic.as_str(), sent.as_object_mut().unwrap().remove("id")), ("1/command", Some(json!(id))));
        assert!(same(&sent, &c), "转发内容与原指令不一致 {sent} {c}");

        let x = next_of(&mut s, "command").await;
        assert!(x["id"] == id && x["ok"].is_null() && x["who"] == "管理员" && x["t"] == T + 5 && same(&x["command"], &c));
        let why = if id == 6 { "小车离线" } else { "" };
        r.hear("event", json!({"t": T + 5, "type": "reply", "id": id, "ok": id != 6, "why": why}));
        let x = next_of(&mut s, "command").await;
        assert!(x["id"] == id && x["ok"] == (id != 6) && x["why"] == why);
    }
    let log = r.get("/api/commands?limit=2").await;
    assert!(len(&log) == 2 && log[0]["id"] == 6 && log[0]["why"] == "小车离线");
    chrono::DateTime::parse_from_rfc3339(log[0]["time"].as_str().unwrap()).unwrap();
    assert_eq!(r.get("/api/commands?before=2").await[0]["command"]["type"], "plan");
    assert_eq!(r.get("/api/events").await, json!([])); // 响应不计入事件
}

#[tokio::test]
async fn malformed_commands_are_rejected() {
    let r = Rig::new().await;
    let device = |key: &str, v: Value| {
        let mut c = json!({"type": "device", "zone": 1, "device": "heat", "value": 1});
        c[key] = v;
        c
    };
    for bad in [
        json!(null),
        json!([1]),
        json!({}),
        json!({"type": "reboot"}),
        json!({"type": "auto", "x": 1}),
        json!({"type": "plan", "plan": []}),
        json!({"type": "plan", "plan": vec![(0, 15, 80); 7]}),
        json!({"type": "plan", "plan": [[0, 15]]}),
        json!({"type": "plan", "plan": [[-1, 15, 80]]}),
        json!({"type": "plan", "plan": [["0", 15, 80]]}),
        json!({"type": "device", "zone": 1, "device": "heat"}), // 缺少 value，不得视为恢复自动控制
        device("device", json!("bomb")),
        device("zone", json!(1.5)),
        device("value", json!("1")),
        device("minutes", json!(-5)),
        json!({"type": "car"}),
        json!({"type": "car", "zone": "3"}),
        json!({"type": "update", "file": "../x"}), // 固件文件名只能由后端填写
    ] {
        let (code, m) = r.post("/api/commands", bad.clone()).await;
        assert!(code == 400 && m["why"].is_string(), "{bad} {code}");
    }
    assert_eq!(r.call("POST", "/api/commands", "{").await.0, 400);
    assert_eq!(r.call("POST", "/api/commands", " ".repeat(11_000)).await.0, 413);
    assert!(r.sent().is_empty());
}

#[tokio::test]
async fn decimals_are_rounded_to_fit_controller_limit() {
    let r = Rig::new().await;
    let plan: Vec<_> = (0..6).map(|i| (1435 + i, 17.123456789, 83.987654321)).collect();
    assert_eq!(r.post("/api/commands", json!({"type": "plan", "plan": plan})).await.0, 200);
    let text = r.sent()[0].1.to_string();
    assert!(text.len() < 200 && text.contains("[1435,17.12,83.99]"), "{text}");
    r.post("/api/commands", json!({"type": "device", "zone": 1, "device": "window", "value": 1.0 / 3.0})).await;
    assert_eq!(r.sent()[0].1["value"], 0.333);
}

#[tokio::test]
async fn offline_controller_is_reported() {
    let r = Rig::new().await;
    r.hear("online/esp32", "0");
    let (code, m) = r.post("/api/commands", json!({"type": "auto"})).await;
    assert!(code == 503 && m["why"].is_string());
    r.hear("online/esp32", "1");
    r.broken.store(true, SeqCst); // 发送时连接断开
    assert_eq!(r.post("/api/commands", json!({"type": "auto"})).await.0, 503);
    let log = r.get("/api/commands").await;
    assert!(len(&log) == 1 && log[0]["ok"] == false && log[0]["why"].is_string());
}

#[tokio::test]
async fn command_times_out_after_ten_seconds_but_late_reply_counts() {
    let r = Rig::new().await;
    for _ in 0..3 {
        r.post("/api/commands", json!({"type": "auto"})).await;
    }
    let ok = async || r.get("/api/commands").await.as_array().unwrap().iter().map(|c| c["ok"].clone()).collect::<Vec<_>>();
    let reply = |house, id, ok| r.from(house, "event", json!({"t": T, "type": "reply", "id": id, "ok": ok}));
    reply("1", 1, true);
    r.from("2", "online/esp32", "1");
    reply("2", 2, true); // 其他大棚的响应无效
    assert_eq!(ok().await, [Value::Null, Value::Null, true.into()]);
    tokio::time::sleep(Duration::from_millis(10_500)).await;
    assert_eq!(ok().await, [false, false, true]);
    assert_eq!(r.get("/api/commands").await[0]["why"], "控制器响应超时");
    reply("1", 3, true); // 断网恢复后续传的响应，以其为准
    reply("1", 3, false); // 已成功的不再更改
    assert_eq!(ok().await, [true, false, true]);
}

#[tokio::test]
async fn pending_commands_fail_after_restart() {
    let r = Rig::new().await;
    r.post("/api/commands", json!({"type": "auto"})).await;
    let r = r.again();
    let log = r.get("/api/commands").await;
    assert!(log[0]["ok"] == false && log[0]["why"].as_str().unwrap().contains("重启"));
}

#[tokio::test]
async fn commands_are_routed_per_house() {
    let r = Rig::new().await;
    r.from("bei-2", "online/esp32", "1");
    assert_eq!(r.post("/api/commands?house=bei-2", json!({"type": "auto"})).await.0, 200);
    assert_eq!(r.sent()[0].0, "bei-2/command");
    assert_eq!((len(&r.get("/api/commands").await), len(&r.get("/api/commands?house=bei-2").await)), (0, 1));
    assert_eq!(r.post("/api/commands?house=no", json!({"type": "auto"})).await.0, 404);
}

#[tokio::test]
async fn simulation_commands() {
    let r = Rig::new().await;
    for ok in [
        json!({"type": "speed", "value": 30.0}),
        json!({"type": "door", "zone": 1, "minutes": 5}),
        json!({"type": "splash", "zone": 2, "minutes": 3}),
        json!({"type": "jump", "zone": 3, "value": -8.0}),
        json!({"type": "mute", "zone": 4, "minutes": 9}),
        json!({"type": "swap", "zone": 1, "minutes": 5}),
    ] {
        assert_eq!(r.post("/api/sim", ok.clone()).await, (204, Value::Null));
        assert_eq!(r.sent(), [("1/sim".to_string(), ok)]);
    }
    for bad in [json!({"type": "speed"}), json!({"type": "fire"}), json!({"type": "door", "zone": 1}), json!({"type": "speed", "value": 1, "x": 1})] {
        assert_eq!(r.post("/api/sim", bad).await.0, 400);
    }
    r.hear("online/sim", "0"); // 仿真程序离线
    assert_eq!(r.post("/api/sim", json!({"type": "speed", "value": 1})).await.0, 503);
    assert!(r.sent().is_empty() && r.get("/api/commands").await == json!([]));
}
