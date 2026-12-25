//! 群机器人推送。在本机运行模拟的群机器人，并记录收到的消息
use crate::rig::*;
use axum::http::Uri;
use std::collections::HashMap;

struct Fake {
    port: u16,
    got: Arc<Mutex<Vec<(String, Value, Instant)>>>,
}

impl Fake {
    /// 由请求路径指定应答内容
    async fn new() -> Fake {
        let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let (port, got) = (l.local_addr().unwrap().port(), Arc::<Mutex<Vec<_>>>::default());
        let (seen, count) = (got.clone(), Mutex::new(HashMap::new()));
        let answer = Arc::new(move |path: String, body: Value| {
            seen.lock().unwrap().push((path.clone(), body, Instant::now()));
            let mut count = count.lock().unwrap();
            let n = count.entry(path.clone()).or_insert(0);
            *n += 1;
            let bad = |code: i64| (200, json!({"errcode": code, "errmsg": "平台错误说明", "code": code, "msg": "平台错误说明"}).to_string());
            match path.as_str() {
                "/twice" if *n <= 2 => bad(-1),
                p if p.starts_with("/code/") => bad(p[6..].parse().unwrap()),
                "/500" => (500, "Internal Server Error".into()),
                "/html" => (200, "<html></html>".into()),
                "/moved" => (302, String::new()),
                _ => bad(0),
            }
        });
        let web = Router::new().fallback(async move |uri: Uri, body: String| {
            if uri.path() == "/slow" {
                tokio::time::sleep(Duration::from_secs(20)).await;
            }
            let (code, text) = answer(uri.path().into(), serde_json::from_str(&body).unwrap());
            Response::builder().status(code).header("Location", "/ok").body(Body::from(text)).unwrap()
        });
        tokio::spawn(async move { axum::serve(l, web).await });
        Fake { port, got }
    }

    fn at(&self, to: &str, path: &str) -> Value {
        json!({"notify": {"to": to, "url": format!("http://127.0.0.1:{}{path}", self.port)}})
    }

    /// 等待收到 n 条消息，返回企业微信格式的正文
    async fn texts(&self, n: usize) -> Vec<String> {
        for _ in 0..200 {
            if self.got.lock().unwrap().len() >= n {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        self.got.lock().unwrap().iter().map(|g| g.1["text"]["content"].as_str().unwrap().to_string()).collect()
    }
}

#[tokio::test]
async fn payload_format_per_platform() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    let text = "【智慧大棚】1 号大棚：测试消息，群机器人推送配置成功";
    assert_eq!(r.post("/api/notify/test", json!({})).await, (200, json!({"ok": false, "why": "尚未配置群机器人"})));
    for (to, want) in [
        ("wecom", json!({"msgtype": "text", "text": {"content": text}})),
        ("dingtalk", json!({"msgtype": "text", "text": {"content": text}})),
        ("feishu", json!({"msg_type": "text", "content": {"text": text}})),
    ] {
        assert_eq!(r.post("/api/settings", fake.at(to, "/ok")).await.0, 200);
        assert_eq!(r.post("/api/notify/test", json!({})).await, (200, json!({"ok": true, "why": null})));
        assert_eq!(fake.got.lock().unwrap().pop().unwrap().1, want);
    }
}

#[tokio::test]
async fn failure_reason_is_reported_even_for_http_200() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    for (to, path, part) in [
        ("wecom", "/code/93000", "机器人不存在"),
        ("dingtalk", "/code/300005", "机器人不存在"),
        ("feishu", "/code/19001", "机器人不存在"),
        ("dingtalk", "/code/310000", "自定义关键词"),
        ("feishu", "/code/19024", "自定义关键词"),
        ("wecom", "/code/45009", "已限流"),
        ("wecom", "/code/7", "平台错误说明（7）"),
        ("feishu", "/500", "HTTP 500"),
        ("wecom", "/html", "返回异常"),
        ("wecom", "/moved", "HTTP 302"), // 不跟随重定向，防止被引导至内网地址
    ] {
        assert_eq!(r.post("/api/settings", fake.at(to, path)).await.0, 200);
        let m = r.post("/api/notify/test", json!({})).await.1;
        assert!(m["ok"] == false && m["why"].as_str().unwrap().contains(part), "{path} {m}");
    }
    assert_eq!(fake.got.lock().unwrap().len(), 10);
}

/// 各类报警的推送正文；短时间内的多条合并为一条消息
#[tokio::test]
async fn text_of_each_alarm_kind() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    let all = [
        ("cold", "T", json!(9), 10),
        ("hot", "T", json!(34.56), 10),
        ("wet", "RHfix", json!(93), 30),
        ("co2", "CO2fix", json!(1600), 10),
        ("dry", "soil", json!(50), 30),
        ("bias", "RH", json!(95), 0), // 提示级，不推送
        ("lost", "lost", json!(1), 0),
        ("guard", "guard", json!(1), 0),
    ];
    for (kind, key, bad, wait) in all.clone() {
        r.from(kind, "online/esp32", "1");
        assert_eq!(r.post(&format!("/api/settings?house={kind}"), fake.at("wecom", "/ok")).await.0, 200);
        for t in 0..=wait {
            let mut m = state(T + t);
            m["zones"][1][key] = bad.clone();
            if kind == "guard" {
                m["zones"][1]["T"] = 36.into();
            }
            r.from(kind, "state", m);
        }
    }
    r.from("cold", "online/esp32", "0");
    r.app.hub.tick(Instant::now() + Duration::from_secs(61));
    let one = fake.texts(1).await;
    let mut lines: Vec<_> = one[0].lines().collect();
    lines.sort();
    let mut want = vec![
        "【智慧大棚】大棚 cold：2 区温度 9 ℃，低于阈值 10 ℃ 已持续 10 分钟（12月24日 00:10）",
        "【智慧大棚】大棚 hot：2 区温度 34.6 ℃，高于阈值 33 ℃ 已持续 10 分钟（12月24日 00:10）",
        "【智慧大棚】大棚 wet：2 区湿度 93%，高于阈值 90% 已持续 30 分钟（12月24日 00:30）",
        "【智慧大棚】大棚 co2：2 区 CO₂ 1600 ppm，高于阈值 1500 ppm 已持续 10 分钟（12月24日 00:10）",
        "【智慧大棚】大棚 dry：2 区土壤水分 50%，低于阈值 60% 已持续 30 分钟（12月24日 00:30）",
        "【智慧大棚】大棚 lost：2 区传感器通信中断，设备保持当前开度，请检查接线与供电（12月24日 00:00）",
        "【智慧大棚】大棚 guard：2 区温度 36 ℃，超过安全上限，控制器已强制开启风机和侧窗，关闭加热和补光（12月24日 00:00）",
        "【智慧大棚】大棚 cold：控制器已离线 1 分钟，请检查大棚的供电与网络。断网期间控制器按原设定继续运行（12月24日 00:10）",
    ];
    want.sort();
    assert_eq!(lines, want);

    r.from("cold", "online/esp32", "1");
    for (kind, ..) in all {
        for t in 31..=36 {
            r.from(kind, "state", state(T + t));
        }
    }
    let two = fake.texts(2).await;
    let mut lines: Vec<_> = two[1].lines().collect();
    lines.sort();
    let mut want = vec![
        "【智慧大棚】大棚 cold：2 区温度已恢复正常，当前 16.1 ℃（12月24日 00:36）",
        "【智慧大棚】大棚 hot：2 区温度已恢复正常，当前 16.1 ℃（12月24日 00:36）",
        "【智慧大棚】大棚 wet：2 区湿度已恢复正常，当前 84.9%（12月24日 00:36）",
        "【智慧大棚】大棚 co2：2 区 CO₂ 已恢复正常，当前 790 ppm（12月24日 00:36）",
        "【智慧大棚】大棚 dry：2 区土壤水分已恢复正常，当前 75.2%（12月24日 00:36）",
        "【智慧大棚】大棚 lost：2 区传感器通信已恢复（12月24日 00:36）",
        "【智慧大棚】大棚 guard：2 区温度恢复至 16.1 ℃，安全保护已解除（12月24日 00:36）",
        "【智慧大棚】大棚 cold：控制器已恢复连接（12月24日 00:36）",
    ];
    want.sort();
    assert_eq!(lines, want);
}

#[tokio::test]
async fn disabling_and_acknowledging_are_not_pushed() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    r.post("/api/settings", fake.at("wecom", "/ok")).await;
    r.run(0, 0, |m| m["zones"][0]["lost"] = 1.into());
    assert_eq!(fake.texts(1).await.len(), 1);
    r.post("/api/alarms/seen", json!({})).await;
    r.post("/api/settings", json!({"alarms": {"lost": {"on": false}}})).await;
    tokio::time::sleep(Duration::from_secs(5)).await;
    assert_eq!(fake.texts(1).await.len(), 1);
}

#[tokio::test]
async fn failed_push_is_retried_up_to_three_attempts() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    for (house, path) in [("a", "/twice"), ("b", "/500")] {
        r.from(house, "online/esp32", "1");
        r.post(&format!("/api/settings?house={house}"), fake.at("wecom", path)).await;
        let mut m = state(T);
        m["zones"][0]["lost"] = 1.into();
        r.from(house, "state", m);
    }
    tokio::time::sleep(Duration::from_secs(36)).await;
    for path in ["/twice", "/500"] {
        let got: Vec<_> = fake.got.lock().unwrap().iter().filter(|g| g.0 == path).cloned().collect();
        assert_eq!(got.len(), 3, "{path}");
        assert!(got[0].1 == got[1].1 && got[1].1 == got[2].1); // 三次内容相同
        assert!(got[1].2 - got[0].2 > Duration::from_secs(4) && got[2].2 - got[1].2 > Duration::from_secs(15));
    }
}

#[tokio::test]
async fn slow_robot_does_not_block_data() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    r.post("/api/settings", fake.at("wecom", "/slow")).await;
    r.run(0, 0, |m| m["zones"][0]["lost"] = 1.into());
    tokio::time::sleep(Duration::from_secs(5)).await; // 此时正在发送
    let start = Instant::now();
    r.run(1, 1000, |m| m["zones"][0]["lost"] = ((m["t"].as_u64().unwrap() / 10 % 2) as u8).into());
    assert!(start.elapsed() < Duration::from_secs(4));
    assert_eq!(r.get("/api/state").await["state"]["t"], T + 1000);
    let m = r.post("/api/notify/test", json!({})).await.1; // 10 s 后响应超时
    assert!(m["ok"] == false && m["why"].as_str().unwrap().contains("响应超时"), "{m}");
}

#[tokio::test]
async fn pending_messages_are_sent_on_exit() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    r.post("/api/settings", fake.at("wecom", "/ok")).await;
    r.run(0, 0, |m| m["zones"][0]["lost"] = 1.into());
    let app = r.app.clone();
    tokio::task::spawn_blocking(move || app.hub.notify.finish()).await.unwrap();
    assert_eq!(fake.got.lock().unwrap().len(), 1); // 未等待合并窗口结束
}

/// 仿真启动时先回放一周的历史数据：报警照常记录，但不推送至群机器人，也不判定控制器离线；回放结束后恢复正常处理
#[tokio::test]
async fn history_replay_is_not_pushed() {
    let fake = Fake::new().await;
    let r = Rig::with(Some(fake.port)).await;
    r.post("/api/settings", fake.at("wecom", "/ok")).await;
    let url = listen(&r).await;
    let mut s = page(&url, &r, "1").await;
    r.hear("online/esp32", "0");
    r.hear("online/sim", "2");
    r.run(0, 0, |m| m["zones"][0]["lost"] = 1.into());
    assert_eq!(next_of(&mut s, "alarm").await["past"], true); // 客户端据此不提醒
    r.app.hub.tick(Instant::now() + Duration::from_secs(600));
    assert!(r.alarms().await.len() == 1 && r.get("/api/state").await["online"]["sim"] == true);
    r.hear("online/sim", "1");
    r.app.hub.tick(Instant::now() + Duration::from_secs(59));
    assert_eq!(r.alarms().await.len(), 1);
    r.hear("online/esp32", "1");
    r.run(1, 1, |m| (m["zones"][0]["lost"], m["zones"][1]["lost"]) = (1.into(), 1.into()));
    let new = next_of(&mut s, "alarm").await;
    assert!(new["zone"] == 2 && new.get("past").is_none(), "{new}");
    let text = fake.texts(1).await;
    assert!(text.len() == 1 && text[0].lines().count() == 1 && text[0].contains("2 区"), "{text:?}");
}
