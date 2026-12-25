//! 数据的接收、存储与查询：大棚、曲线、日报、导出、事件和农事记录
use crate::rig::*;

async fn ids(r: &Rig) -> Vec<String> {
    r.get("/api/houses").await.as_array().unwrap().iter().map(|h| h["id"].as_str().unwrap().to_string()).collect()
}

/// 1 号大棚 1 区有数据的各分钟，以及指定列的数值
async fn curve(r: &Rig, key: &str) -> (Vec<u64>, Vec<Option<f64>>) {
    let h = r.get(&format!("/api/history?zone=1&from=0&to={}", T + 1400)).await;
    let c = h.pointer(key).unwrap().as_array().unwrap().iter().map(|x| x.as_f64()).collect();
    (h["t"].as_array().unwrap().iter().map(|t| t.as_u64().unwrap() - T as u64).collect(), c)
}

// ---- 大棚 ----
#[tokio::test]
async fn new_houses_register_automatically_up_to_64() {
    let r = Rig::new().await;
    for bad in ["", "A", "a_b", "a b", "12345678901234567", "棚", "..", "a/b"] {
        assert!(!r.from(bad, "state", state(T)) && !r.from(bad, "online/esp32", "1"), "{bad}");
    }
    let info = json!({"version": "1.0.0", "chip": "a", "ip": "b", "boot": "power"}).to_string();
    let event = json!({"t": T, "type": "boot"}).to_string();
    for (topic, m) in [
        ("past", state(T).to_string()),
        ("truth", truth(T).to_string()),
        ("event", event),
        ("info", info),
        ("online/car", "1".into()),
        ("online/sim", "1".into()),
        ("online/esp32", "0".into()),
        ("state", "{}".into()),
    ] {
        assert!(!r.from("9", topic, m), "{topic}");
    }
    assert_eq!(ids(&r).await, ["1"]);
    assert!(r.from("b", "online/esp32", "1") && !r.from("b", "online/esp32", "1")); // 仅首次视为新接入
    assert!(r.from("a", "state", state(T)));
    assert_eq!(ids(&r).await, ["1", "b", "a"]); // 按接入顺序排列
    assert_eq!(ids(&r.again()).await, ["1", "b", "a"]);

    let h = r.get("/api/houses").await;
    assert_eq!(h[2], json!({"id": "a", "name": "大棚 a", "online": {"esp32": false, "car": false, "sim": false}, "state": state(T), "alarms": 0}));
    assert!(h[1]["state"].is_null() && h[1]["online"]["esp32"] == true);
    for i in 0..100 {
        r.from(&format!("x{i}"), "state", state(T));
    }
    assert_eq!(ids(&r).await.len(), 64);
    r.run(5, 5, |_| {}); // 已接入的大棚不受影响
    assert_eq!(r.get("/api/state").await["state"]["t"], T + 5);
}

#[tokio::test]
async fn houses_are_isolated() {
    let r = Rig::new().await;
    r.run(0, 3, |_| {});
    r.from("2", "state", state(T + 9));
    r.from("2", "event", json!({"t": T, "type": "boot", "reason": "power"}));
    r.post("/api/notes?house=2", json!({"zone": 1, "kind": "water", "t": T})).await;
    for (house, t, events) in [("1", T + 3, 0), ("2", T + 9, 1)] {
        assert_eq!(r.get(&format!("/api/state?house={house}")).await["state"]["t"], t);
        assert_eq!(len(&r.get(&format!("/api/events?house={house}")).await), events);
        assert_eq!(len(&r.get(&format!("/api/notes?house={house}")).await), events);
        assert_eq!(r.get(&format!("/api/history?house={house}&zone=1&from=0&to={}", T + 99)).await["t"][0], if house == "1" { T } else { T + 9 });
    }
    for path in ["/api/state", "/api/state?house="] {
        assert_eq!(r.get(path).await["state"]["t"], T + 3); // 未指定时取第一座
    }
    for path in ["state", "events", "alarms", "settings", "notes", "commands", "history?zone=1&from=0&to=1", "days?from=0&to=1", "export?from=0&to=1"] {
        let sign = if path.contains('?') { '&' } else { '?' };
        assert_eq!(r.call("GET", &format!("/api/{path}{sign}house=no"), "").await.0, 404, "{path}");
    }
}

#[tokio::test]
async fn queries_are_empty_without_houses() {
    let r = Rig::new().await;
    r.sql("DELETE FROM house");
    let r = r.again();
    assert_eq!(r.get("/api/state").await, json!({"state": null, "car": null, "online": {"esp32": false, "car": false, "sim": false}, "info": null, "alarms": []}));
    for path in ["houses", "events", "alarms", "notes", "commands", "days?from=1&to=2"] {
        assert_eq!(r.get(&format!("/api/{path}")).await, json!([]), "{path}");
    }
    assert_eq!(r.get("/api/history?zone=1&from=0&to=99").await["t"], json!([]));
    for path in ["settings", "export?from=0&to=1"] {
        assert_eq!(r.call("GET", &format!("/api/{path}"), "").await.0, 404, "{path}");
    }
    assert_eq!(r.post("/api/notes", json!({"zone": 0, "kind": "water", "t": T})).await.0, 404);
    assert_eq!(r.post("/api/commands", json!({"type": "auto"})).await.0, 503);
}

// ---- 分钟数据 ----
#[tokio::test]
async fn latest_state_is_last_received_not_largest_time() {
    let r = Rig::new().await;
    r.hear("online/sim", "0");
    r.run(100, 100, |_| {});
    r.hear("past", state(T + 200)); // 续传的数据仅保存
    assert_eq!(r.get("/api/state").await["state"]["t"], T + 100);
    r.run(30, 30, |_| {}); // 非仿真大棚校时导致时间回退
    assert_eq!(r.get("/api/state").await["state"]["t"], T + 30);
    assert_eq!(r.again().get("/api/state").await["state"], state(T + 30));
    assert_eq!(curve(&r, "/T").await.0, [30, 100, 200]);
}

#[tokio::test]
async fn one_record_per_minute() {
    let r = Rig::new().await;
    for (topic, temp) in [("state", 1.0), ("past", 2.0), ("state", 3.0)] {
        let mut m = state(T);
        m["zones"][0]["T"] = temp.into();
        r.hear(topic, m);
        r.hear("truth", truth(T));
    }
    assert_eq!(curve(&r, "/T").await, (vec![0], vec![Some(3.0)]));
    assert_eq!(curve(&r, "/truth/T").await.1, [Some(16.08)]);
}

#[tokio::test]
async fn rewind_clears_later_data_only_for_simulation() {
    for sim in [true, false] {
        let r = Rig::new().await;
        r.hear("online/sim", sim as u8);
        for t in 0..=200 {
            r.hear("truth", truth(T + t));
            r.run(t, t, |m| m["zones"][0]["lost"] = ((t == 90 || t == 180) as u8).into());
            if t % 100 == 50 {
                r.hear("event", json!({"t": T + t, "type": "boot", "reason": "power"}));
                r.post("/api/notes", json!({"zone": 0, "kind": "water", "t": T + t})).await;
                r.post("/api/commands", json!({"type": "auto"})).await;
            }
        }
        r.from("2", "state", state(T + 200));
        let count = async || (curve(&r, "/T").await.0.len(), len(&r.get("/api/events").await), r.alarms().await.len());
        r.run(141, 141, |_| {}); // 仅回退 59 min，不判定为重新启动
        assert_eq!(count().await, (201, 2, 2));
        r.run(200, 200, |_| {});
        r.hear("past", state(T + 10)); // 续传的数据不参与判定
        assert_eq!(count().await, (201, 2, 2));

        r.run(140, 140, |_| {});
        assert_eq!(count().await, if sim { (141, 1, 1) } else { (201, 2, 2) });
        assert_eq!(curve(&r, "/truth/T").await.1.iter().flatten().count(), if sim { 141 } else { 201 });
        assert_eq!(r.get("/api/state").await["state"]["t"], T + 140);
        assert_eq!((len(&r.get("/api/notes").await), len(&r.get("/api/commands").await)), (2, if sim { 1 } else { 2 })); // 农事记录保留
        assert_eq!(r.get(&format!("/api/history?house=2&zone=1&from=0&to={}", T + 999)).await["t"], json!([T + 200])); // 其他大棚不受影响
    }
}

#[tokio::test]
async fn history_is_columnar_with_nulls_for_lost_data() {
    let r = Rig::new().await;
    r.run(0, 2, |m| {
        let t = m["t"].as_u64().unwrap() as u32 - T;
        m["zones"][1]["lost"] = ((t == 1) as u8).into();
        m["zones"][1]["u"][0] = (t as f64 / 4.0).into();
    });
    r.hear("truth", truth(T));
    r.hear("truth", truth(T + 3)); // 该分钟无控制器数据，仍返回真值
    let h = r.get(&format!("/api/history?zone=2&from={T}&to={}&stats=1", T + 3)).await;
    assert!(r.get(&format!("/api/history?zone=2&from={T}&to={}", T + 3)).await["stats"].is_null()); // 1.1.0 及以前的客户端无法处理该字段
    let (n, z) = (Value::Null, 0.0);
    let steady = |x: f64| json!([x, x, x, null]);
    assert_eq!(
        h,
        json!({
            "t": [T, T + 1, T + 2, T + 3], "T": [16.12, n, 16.12, n], "RH": [83.7, n, 83.7, n], "CO2": [812.0, n, 812.0, n], "soil": [75.2, n, 75.2, n],
            "RHfix": [84.9, n, 84.9, n], "CO2fix": [790.0, n, 790.0, n],
            "u": [[0.0, 0.25, 0.5, n], steady(0.1), steady(z), steady(0.2), steady(z), steady(z), steady(1.0), steady(z)],
            "out": {"T": steady(-3.2), "RH": steady(78.0), "G": steady(120.0)}, "set": {"T": steady(16.1), "RH": steady(84.0)},
            "truth": {"T": [16.08, n, n, 16.08], "RH": [85.0, n, n, 85.0], "CO2": [780.0, n, n, 780.0], "soil": [75.0, n, n, 75.0]},
            "stats": {"T": [16.12, 16.12, 16.12], "RH": [84.9, 84.9, 84.9], "CO2": [790.0, 790.0, 790.0], "soil": [75.2, 75.2, 75.2], "wet": 0, "on": [2, 3, 0, 3, 0, 0, 3, 0]},
        })
    );
    for bad in ["zone=0&from=0&to=1", "zone=5&from=0&to=1", "zone=1&from=2&to=1", "zone=1&from=0", "zone=a&from=0&to=1", "zone=1&from=-1&to=1", ""] {
        let (code, m) = r.call("GET", &format!("/api/history?{bad}"), "").await;
        assert!(code == 400 && m["why"].is_string(), "{bad}");
    }
}

#[tokio::test]
async fn long_history_is_averaged() {
    let r = Rig::new().await;
    r.sql(&format!(
        "WITH n(t) AS (SELECT 0 UNION ALL SELECT t + 1 FROM n WHERE t < 44639) INSERT INTO zone_minute (house, zone, t, temp, rh_fix, heat, fan)
         SELECT '1', 1, {T} + t, t % 2, iif(t % 100 = 50, 95, 80), 1, t % 60 = 0 FROM n"
    ));
    for (span, most) in [(1500, 1500), (1501, 1500), (44640, 1500)] {
        for from in [0, T] {
            if from == 0 && span != 44640 {
                continue; // from 为 0 表示查询全部数据
            }
            let h = r.get(&format!("/api/history?zone=1&from={from}&to={}&stats=1", T + span - 1)).await;
            let n = len(&h["t"]);
            assert!(n <= most && n >= most / 2, "{span} min 返回 {n} 个点");
            assert!(h["u"].as_array().unwrap().iter().all(|c| len(c) == n) && len(&h["truth"]["soil"]) == n);
            if span > 1500 {
                assert!(h["T"][5].as_f64().unwrap() > 0.4 && h["T"][5].as_f64().unwrap() < 0.6);
            }
            // 统计不受合并影响
            let s = &h["stats"];
            assert!(s["T"][0] == 0.0 && s["T"][2] == 1.0 && s["RH"][0] == 80.0 && s["RH"][2] == 95.0 && s["CO2"].is_null(), "{s}");
            assert_eq!((&s["wet"], &s["on"]), (&json!((span + 49) / 100), &json!([span, (span + 59) / 60, 0, 0, 0, 0, 0, 0])));
        }
    }
}

/// 操作记录采用同一时间：连接仿真时为仿真时间，否则为服务器时钟，控制器离线后不停留在最近一次上报的时间
#[tokio::test]
async fn records_share_one_clock() {
    let r = Rig::new().await;
    r.hear("online/sim", "1");
    r.run(0, 200, |_| {});
    r.join("甲", "viewer").await;
    assert_eq!(r.post("/api/settings", json!({"area": 500})).await.0, 200);
    let all = r.get("/api/commands").await;
    assert!(all[0]["command"]["type"] == "settings" && all[1]["command"]["type"] == "member" && all[0]["t"] == T + 200 && all[1]["t"] == T + 200, "{all}");

    r.run(20, 20, |_| {}); // 仿真重新启动，上一次运行的记录均清除
    assert_eq!(len(&r.get("/api/commands").await), 0);

    r.hear("online/sim", "0");
    r.hear("online/esp32", "0");
    assert_eq!(r.post("/api/settings", json!({"area": 600})).await.0, 200);
    let (t, now) = (r.get("/api/commands").await[0]["t"].as_u64().unwrap() as u32, greenhouse_server::minute_now());
    assert!(now.abs_diff(t) < 2, "{t} {now}");

    let ahead = now + 3000 - T; // 仿真时间超前时断开连接，操作记录的时间不早于已有数据
    r.hear("online/sim", "1");
    r.run(ahead, ahead, |_| {});
    r.hear("online/sim", "0");
    assert_eq!(r.post("/api/settings", json!({"area": 700})).await.0, 200);
    assert_eq!(r.get("/api/commands").await[0]["t"], T + ahead);
}

/// 同时接入实际大棚与仿真大棚时，成员、固件等公共记录采用服务器时钟，仿真重新启动不影响这些记录
#[tokio::test]
async fn shared_records_are_kept_beside_a_real_house() {
    let r = Rig::new().await;
    r.hear("online/sim", "1");
    r.run(0, 200, |_| {});
    r.from("2", "state", state(T + 200));
    r.join("甲", "viewer").await;
    let (t, now) = (r.get("/api/commands?house=2").await[0]["t"].as_u64().unwrap() as u32, greenhouse_server::minute_now());
    assert!(now.abs_diff(t) < 2, "{t} {now}");
    r.run(20, 20, |_| {});
    assert_eq!((len(&r.get("/api/commands?house=2").await), curve(&r, "/T").await.0.len()), (1, 21));
}

#[tokio::test]
async fn redelivered_messages_are_not_a_rewind() {
    let r = Rig::new().await;
    r.run(0, 100, |m| m["zones"][0]["lost"] = 1.into());
    for t in 20..=101 {
        let mut m = state(T + t);
        m["zones"][0]["lost"] = 1.into();
        r.app.hub.receive("1", "state", m.to_string().as_bytes(), true);
        assert_eq!(r.get("/api/state").await["state"]["t"], T + t.max(100)); // 仅最后一条尚未处理过
    }
    assert_eq!((curve(&r, "/T").await.0.len(), r.alarms().await.len()), (102, 1));
}

// ---- 日报 ----
#[tokio::test]
async fn daily_report_handles_partial_and_lost_data() {
    let r = Rig::new().await;
    r.post("/api/settings", json!({"alarms": {"wet": {"limit": 88}}})).await;
    for t in 0..720 {
        let mut m = state(T + t);
        m["zones"][0]["T"] = (10 + t % 10).into();
        m["zones"][0]["RHfix"] = if t % 4 == 0 { 89 } else { 85 }.into();
        m["zones"][0]["light"] = (t as f64 / 100.0).into();
        m["zones"][0]["u"] = json!([0.5, 1, 0, 0, 0, 0, 0.25, 0]);
        if t < 120 {
            m["zones"][0]["lost"] = 1.into(); // 过期读数不参与统计，设备运行时长照常计入
            m["zones"][0]["T"] = (-50).into();
        }
        m["zones"][2]["lost"] = 1.into(); // 全天通信中断
        r.hear(if t % 3 == 0 { "past" } else { "state" }, m);
    }
    r.hear("truth", truth(T + 5 * 1440)); // 仅有真值而无控制器数据，视为无数据
    r.hear("state", state(T + 6 * 1440));
    let day = T / 1440;
    let d = r.get(&format!("/api/days?from={}&to={}", day - 5, day + 25)).await;
    assert_eq!(d.as_array().unwrap().iter().map(|d| d["day"].as_u64().unwrap() as u32).collect::<Vec<_>>(), [day, day + 6]);
    assert_eq!(
        d[0]["zones"][0],
        json!({"minutes": 600, "T": [10.0, 14.5, 19.0], "RH": [85.0, 86.0, 89.0], "CO2": [790.0, 790.0, 790.0], "wet": 150, "light": 7.19, "hours": [6.0, 12.0, 0.0, 0.0, 0.0, 0.0, 3.0, 0.0]})
    );
    let z = &d[0]["zones"][2];
    assert!(z["minutes"] == 0 && z["T"].is_null() && z["RH"].is_null() && z["CO2"].is_null() && z["wet"] == 0 && z["hours"][0] == 5.04 && len(&d[0]["zones"]) == 4);
    assert_eq!(d[1]["zones"][3]["minutes"], 1);
    for bad in ["from=5&to=4", "from=1&to=32", "from=1", "from=1&to=99999999", "from=a&to=1"] {
        assert_eq!(r.call("GET", &format!("/api/days?{bad}"), "").await.0, 400, "{bad}");
    }
}

// ---- 导出 ----
#[tokio::test]
async fn exported_table() {
    let r = Rig::new().await;
    r.post("/api/settings", json!({"zones": [{"name": "=1+1"}, {"name": "-2"}, {"name": "a,\"b\""}, {"name": "+@"}]})).await;
    r.run(480, 481, |m| m["zones"][1]["lost"] = 1.into());
    r.hear("truth", truth(T + 482)); // 仅有真值的分钟不导出
    let a = r.ask("GET", &format!("/api/export?from={}&to={}", T + 480, T + 490), "").await;
    assert_eq!(a.status().as_u16(), 200);
    assert_eq!(a.headers()["content-type"], "text/csv; charset=utf-8");
    assert_eq!(a.headers()["content-disposition"], "attachment; filename=\"greenhouse-1-20261224-20261224.csv\"");
    let b = to_bytes(a.into_body(), usize::MAX).await.unwrap();
    assert_eq!(b[..3], [0xEF, 0xBB, 0xBF]); // BOM，供 Excel 识别 UTF-8 编码
    let text = String::from_utf8(b[3..].to_vec()).unwrap();
    let lines: Vec<_> = text.split("\r\n").collect();
    assert_eq!(lines.len(), 1 + 8 + 1);
    assert!(lines[0].starts_with("时间,区号,区名,温度 ℃,湿度 %RH,湿度读数 %RH,") && lines[0].split(',').count() == 23);
    assert_eq!(lines[1], "2026-12-24 08:00,1,\"'=1+1\",16.12,84.9,83.7,790,812,75.2,8.2,0.42,0.1,0,0.2,0,0,1,0,-3.2,78,120,16.1,84");
    assert_eq!(lines[2], "2026-12-24 08:00,2,\"'-2\",,,,,,,8.2,0.42,0.1,0,0.2,0,0,1,0,-3.2,78,120,16.1,84"); // 通信中断时为空，负数不加单引号
    assert!(lines[3].starts_with("2026-12-24 08:00,3,\"a,\"\"b\"\"\",") && lines[4].contains("\"'+@\"") && lines[5].starts_with("2026-12-24 08:01,1,"));

    for bad in [format!("from={T}&to={}", T + 31 * 1440), format!("from={T}&to={}", T - 1), "from=0&to=4294967295".into(), "from=0".into()] {
        assert_eq!(r.call("GET", &format!("/api/export?{bad}"), "").await.0, 400, "{bad}");
    }
}

// ---- 事件与农事记录 ----
#[tokio::test]
async fn events_are_unique_and_paginated() {
    let r = Rig::new().await;
    for t in [0, 0, 1, 1, 2, 0] {
        r.hear("event", json!({"t": T + t, "type": "lost", "zone": 1}));
    }
    r.hear("event", json!({"t": T, "type": "lost", "zone": 2})); // 同一分钟的另一事件
    r.hear("event", json!({"t": T, "type": "reply", "id": 1, "ok": true}));
    let all = r.get("/api/events").await;
    assert_eq!(all.as_array().unwrap().iter().map(|e| e["t"].as_u64().unwrap() as u32 - T).collect::<Vec<_>>(), [0, 2, 1, 0]);
    assert!(all[0]["zone"] == 2 && all[3]["zone"] == 1);
    assert_eq!(r.get(&format!("/api/events?before={}&limit=1", all[1]["n"])).await, json!([all[2]]));
    for (limit, n) in [(0, 1), (9999, 4)] {
        assert_eq!(len(&r.get(&format!("/api/events?limit={limit}")).await), n);
    }
    assert_eq!(r.call("GET", "/api/events?before=a", "").await.0, 400);
}

#[tokio::test]
async fn farm_notes() {
    let r = Rig::new().await;
    let (w, o) = (r.join("测试用户", "operator").await, r.join("测试用户2", "operator").await);
    let (code, n) = w.post("/api/notes", json!({"zone": 2, "kind": "water", "text": " 滴灌 20 分钟 ", "t": T + 5})).await;
    assert_eq!((code, &n), (200, &json!({"id": 1, "t": T + 5, "zone": 2, "kind": "water", "text": "滴灌 20 分钟", "who": "测试用户"})));
    r.post("/api/notes", json!({"zone": 0, "kind": "harvest", "t": T + 5})).await; // 内容可以省略
    r.post("/api/notes", json!({"zone": 0, "kind": "other", "text": "补录前一天的作业", "t": T - 1000})).await;
    r.post("/api/notes", json!({"zone": 0, "kind": "feed", "t": T + 9})).await;
    let ids = async |q: &str| r.get(&format!("/api/notes{q}")).await.as_array().unwrap().iter().map(|n| n["id"].as_i64().unwrap()).collect::<Vec<_>>();
    assert_eq!(ids("").await, [4, 2, 1, 3]); // 按作业时间排序
    assert_eq!((ids("?limit=2").await, ids("?limit=2&before=2").await), (vec![4, 2], vec![1, 3]));

    let long = "长".repeat(501);
    for bad in [
        json!({"zone": 5, "kind": "water", "t": T}),
        json!({"zone": -1, "kind": "water", "t": T}),
        json!({"zone": 1, "kind": "dance", "t": T}),
        json!({"zone": 1, "kind": "other", "t": T}),
        json!({"zone": 1, "kind": "other", "text": "  ", "t": T}),
        json!({"zone": 1, "kind": "water", "text": long, "t": T}),
        json!({"zone": 1, "kind": "water"}),
        json!({"zone": 1, "kind": "water", "t": 4e9}),
        json!({"zone": 1, "kind": "water", "t": T, "who": "其他用户"}),
    ] {
        assert_eq!(r.post("/api/notes", bad.clone()).await.0, 400, "{bad}");
    }
    assert_eq!(o.delete("/api/notes/1").await.0, 403); // 非本人添加
    assert_eq!(w.delete("/api/notes/1").await.0, 204);
    assert_eq!(w.delete("/api/notes/1").await.0, 404);
    assert_eq!(r.delete("/api/notes/2").await.0, 204);
    let x = o.post("/api/notes", json!({"zone": 1, "kind": "plant", "text": "字".repeat(500), "t": T})).await.1;
    assert_eq!(r.delete(&format!("/api/notes/{}", x["id"])).await.0, 204); // 管理员可删除任意记录
    assert_eq!(ids("").await, [4, 3]);
    assert_eq!(ids("?before=2").await, [3]); // 作为分页起点的记录已删除，分页仍有效
}

// ---- 异常消息 ----
#[tokio::test]
async fn malformed_messages_are_rejected() {
    let r = Rig::new().await;
    let mut bad: Vec<Vec<u8>> = ["", " ", "{", "null", "[]", "1", "1e999", "\"\"", "{}", "{\"t\":1}", "\u{0}"].iter().map(|s| s.as_bytes().to_vec()).collect();
    bad.extend([b"\xff\xfe\x00".to_vec(), vec![b'['; 100_000], vec![b' '; 5_000_000], "长".repeat(5000).into_bytes()]);
    let good = state(T);
    let mut change = |path: &str, v: Option<Value>| {
        let mut m = good.clone();
        let (parent, key) = path.rsplit_once('/').unwrap();
        let p = m.pointer_mut(parent).unwrap();
        match v {
            Some(v) => p[key] = v,
            None => drop(p.as_object_mut().unwrap().remove(key)),
        }
        bad.push(m.to_string().into_bytes());
    };
    for key in ["/t", "/set", "/out", "/zones", "/out/T", "/set/RH", "/zones/3/T", "/zones/0/RHfix", "/zones/0/sd", "/zones/0/u"] {
        change(key, None);
        change(key, Some(Value::Null));
        change(key, Some("1".into()));
        change(key, Some(json!([1])));
    }
    for (key, v) in [
        ("/t", json!(-1)),
        ("/t", json!(1.5)),
        ("/t", json!(4e9)),
        ("/t", json!(200_000_000)),
        ("/out/T", json!(1e300)),
        ("/zones/1/CO2", json!(-1e9)),
        ("/zones/2/u", json!([0, 0, 0, 0, 0, 0, 0])),
        ("/zones/2/lost", json!(-1)),
    ] {
        change(key, Some(v));
    }
    for n in [3, 5] {
        change("/zones", Some(vec![good["zones"][0].clone(); n].into()));
    }
    let nan = good.to_string().replace("16.12", "NaN").into_bytes();
    bad.push(nan);
    for topic in ["state", "past", "truth", "event", "info", "car/state", "online/car", "command", "car/goal", "", "x", "state/x", "online", "online/x"] {
        for raw in &bad {
            r.app.hub.receive("1", topic, raw, false);
        }
    }
    let s = r.get("/api/state").await;
    assert!(s["state"].is_null() && s["car"].is_null() && s["info"].is_null(), "{s}");
    assert_eq!((r.get("/api/events").await, r.get("/api/commands").await), (json!([]), json!([])));
    assert!(curve(&r, "/T").await.1.iter().all(|x| x.is_none())); // 部分消息作为真值时格式有效，会被保存
    r.run(0, 0, |_| {}); // 后续正常消息照常处理
    assert_eq!(r.get("/api/state").await["state"]["t"], T);

    let odd = json!({"t": T, "type": "未知类型", "x": {"y": [1, 2]}}); // 未知类型的事件照常保存，由客户端处理
    r.hear("event", &odd);
    assert_eq!(r.get("/api/events").await[0]["x"], odd["x"]);
}

/// 删除大棚：清除其全部数据，不影响其他大棚；控制器在线时拒绝删除；再次连接时按新大棚接入
#[tokio::test]
async fn removing_a_house_deletes_its_data() {
    let r = Rig::new().await;
    for house in ["1", "b"] {
        r.from(house, "online/esp32", "1");
        for t in [T, T + 1440, T + 2880] {
            r.from(house, "state", state(t));
            r.from(house, "truth", truth(t));
        }
        r.from(house, "event", json!({"t": T, "type": "boot", "reason": "power"}));
        assert_eq!(r.post(&format!("/api/notes?house={house}"), json!({"zone": 0, "kind": "water", "text": "灌溉", "t": T})).await.0, 200);
    }
    assert_eq!(r.delete("/api/houses/b").await.0, 409);
    r.from("b", "online/esp32", "0");
    assert_eq!(r.delete("/api/houses/b").await.0, 204);
    assert_eq!((r.delete("/api/houses/b").await.0, r.call("GET", "/api/state?house=b", "").await.0), (404, 404));
    assert_eq!(ids(&r).await, ["1"]);
    for (table, left) in [("minute", 3), ("zone_minute", 12), ("event", 1), ("note", 1), ("house", 1)] {
        let n: i64 = rusqlite::Connection::open(r.folder.join("greenhouse.db")).unwrap().query_row(&format!("SELECT COUNT(*) FROM {table}"), [], |r| r.get(0)).unwrap();
        assert_eq!(n, left, "{table}");
    }
    assert_eq!(r.get("/api/commands").await[0]["command"], json!({"type": "house", "do": "remove", "id": "b", "name": "大棚 b"}));
    assert!(!r.from("b", "online/esp32", "0") && r.from("b", "online/esp32", "1")); // 断电时服务器保留的离线消息不触发接入
    assert_eq!(ids(&r).await, ["1", "b"]);
}
