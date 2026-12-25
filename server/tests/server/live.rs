//! WebSocket 实时推送
use crate::rig::*;

#[tokio::test]
async fn connection_without_valid_token_closes_with_4401() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    for first in [json!({"token": "x"}), json!({"house": "1"}), json!("无效内容"), json!({"token": 5})] {
        assert_eq!(next(&mut connect(&url, first).await).await, 4401);
    }
    let mut silent = tokio_tungstenite::connect_async(&url).await.unwrap().0; // 连接后不提交令牌，5 s 后超时关闭
    assert_eq!(next(&mut silent).await, 4401);
}

#[tokio::test]
async fn only_selected_house_is_pushed_and_can_be_switched() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    r.from("2", "online/esp32", "1");
    let (mut a, mut b) = (page(&url, &r, "1").await, page(&url, &r, "2").await);
    let mut c = connect(&url, json!({"token": r.token, "house": ""})).await; // 未指定大棚时取第一座
    assert_eq!(next(&mut c).await["topic"], "hello");
    r.from("2", "state", state(T + 1));
    r.from("1", "state", state(T + 2));
    assert_eq!(next(&mut a).await, json!({"topic": "state", "house": "1", "data": state(T + 2)}));
    assert_eq!(next(&mut b).await, json!({"topic": "state", "house": "2", "data": state(T + 1)}));
    assert_eq!(next(&mut c).await["house"], "1");

    a.send(Message::text("无效内容")).await.unwrap(); // 无法解析的内容被忽略
    a.send(Message::text(r#"{"house": "2"}"#)).await.unwrap();
    tokio::time::sleep(Duration::from_millis(200)).await;
    r.from("1", "state", state(T + 3));
    r.from("2", "state", state(T + 4));
    assert_eq!(next(&mut a).await["data"]["t"], T + 4);

    // 报警推送不限于当前选择的大棚
    let mut m = state(T + 5);
    m["zones"][0]["lost"] = 1.into();
    r.from("1", "state", m);
    let news = next(&mut a).await;
    assert!(news["topic"] == "alarm" && news["house"] == "1" && news["data"]["house"] == "1");
}

#[tokio::test]
async fn client_waits_for_first_house() {
    let r = Rig::new().await;
    r.sql("DELETE FROM house");
    let r = r.again();
    let url = listen(&r).await;
    let mut s = connect(&url, json!({"token": r.token})).await;
    assert_eq!(next(&mut s).await["topic"], "hello");
    r.from("7", "state", state(T));
    r.from("8", "state", state(T));
    r.from("7", "state", state(T + 1));
    let got = [next(&mut s).await, next(&mut s).await, next(&mut s).await, next(&mut s).await];
    assert_eq!((&got[0], &got[2]), (&json!({"topic": "house", "house": "7", "data": {"id": "7"}}), &json!({"topic": "house", "house": "8", "data": {"id": "8"}})));
    assert_eq!((&got[1]["house"], &got[1]["data"]["t"], &got[3]["house"], &got[3]["data"]["t"]), (&json!("7"), &json!(T), &json!("7"), &json!(T + 1)));
}

#[tokio::test]
async fn every_topic_is_pushed() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    let mut s = page(&url, &r, "1").await;
    let car = json!({"t": T as f64 + 0.4, "x": 21.5, "v": 0.3, "state": "drive", "zone": 3, "id": 12});
    let info = json!({"version": "1.1.0", "chip": "ESP32 v3.0", "ip": "10.0.2.15", "boot": "power"});
    for (topic, name, m) in [("state", "state", state(T)), ("car/state", "car", car.clone()), ("truth", "truth", truth(T)), ("info", "info", info.clone())] {
        r.hear(topic, &m);
        assert_eq!(next(&mut s).await, json!({"topic": name, "house": "1", "data": m}));
    }
    r.hear("event", json!({"t": T, "type": "lost", "zone": 3}));
    assert_eq!(next(&mut s).await["data"], json!({"t": T, "type": "lost", "zone": 3, "n": 1}));
    r.hear("online/car", "1"); // 状态未变化，不推送
    r.hear("online/car", "0");
    assert_eq!(next(&mut s).await, json!({"topic": "online", "house": "1", "data": {"esp32": true, "car": false, "sim": true}}));
    let n = r.post("/api/notes", json!({"zone": 1, "kind": "water", "t": T})).await.1;
    assert_eq!(next(&mut s).await, json!({"topic": "note", "house": "1", "data": n}));
    r.delete(&format!("/api/notes/{}", n["id"])).await;
    assert_eq!(next(&mut s).await["data"], json!({"id": n["id"], "gone": true}));
    let now = r.get("/api/state").await;
    assert_eq!(now, json!({"state": state(T), "car": car, "online": {"esp32": true, "car": false, "sim": true}, "info": info, "alarms": []}));
}

#[tokio::test]
async fn stalled_client_does_not_affect_others() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    let _stuck = page(&url, &r, "1").await; // 连接后始终不接收数据
    let mut s = page(&url, &r, "1").await;
    let got = tokio::spawn(async move {
        for t in 0..6000 {
            assert_eq!(next(&mut s).await["data"]["t"], T + t);
        }
    });
    let (start, blank) = (Instant::now(), " ".repeat(6000));
    for t in 0..6000 {
        r.hear("state", format!("{}{blank}", state(T + t))); // 增大消息长度，使阻塞连接的缓冲区尽快写满
        if t % 50 == 0 {
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    }
    got.await.unwrap();
    println!("一个客户端阻塞时，另一个客户端收到全部 6000 条消息，耗时 {:.1} s", start.elapsed().as_secs_f64());
}
