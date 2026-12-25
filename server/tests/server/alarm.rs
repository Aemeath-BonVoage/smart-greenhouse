//! 报警的触发与恢复
use crate::rig::*;

/// 2 区湿度设为 93 %RH
fn wet(m: &mut Value) {
    humid(m, 93.0);
}

/// 同时修改读数，避免触发偏差报警
fn humid(m: &mut Value, rh: f64) {
    m["zones"][1]["RHfix"] = rh.into();
    m["zones"][1]["RH"] = rh.into();
}

fn after(seconds: u64) -> Instant {
    Instant::now() + Duration::from_secs(seconds)
}

/// 逐一验证各类报警：越限达到持续时间后触发；回到阈值以内但未超过回差时不判定恢复；超过回差并稳定 5 min 后恢复
#[tokio::test]
async fn every_kind_applies_duration_hysteresis_and_settling_time() {
    let r = Rig::new().await;
    // 类型，字段，越限值，未超过回差的值，超过回差的值，持续时间（min），级别，阈值
    let all = [
        ("cold", "T", json!(9), json!(10.4), json!(10.5), 10, 2, json!(10.0)),
        ("hot", "T", json!(34), json!(32.6), json!(32.5), 10, 2, json!(33.0)),
        ("wet", "RHfix", json!(93), json!(89.1), json!(89), 30, 1, json!(90.0)),
        ("co2", "CO2fix", json!(1600), json!(1451), json!(1450), 10, 1, json!(1500.0)),
        ("dry", "soil", json!(50), json!(61.9), json!(62), 30, 1, json!(60.0)),
        ("bias", "RH", json!(84.9 - 6.0), json!(84.9 - 4.1), json!(84.9 - 4.0), 0, 0, json!(5.0)),
        ("lost", "lost", json!(1), json!(1), json!(0), 0, 2, Value::Null),
        ("guard", "guard", json!(1), json!(1), json!(0), 0, 2, Value::Null),
    ];
    for (kind, key, bad, better, good, wait, level, limit) in all {
        let feed = |a: u32, b: u32, v: &Value| {
            for t in a..=b {
                let mut m = state(T + t);
                if key == "RHfix" {
                    humid(&mut m, v.as_f64().unwrap())
                } else {
                    m["zones"][1][key] = v.clone()
                }
                r.from(kind, "state", m);
            }
        };
        let now = async || r.get(&format!("/api/alarms?house={kind}")).await;
        feed(0, wait, &good);
        if wait > 0 {
            feed(wait + 1, wait * 2, &bad);
        }
        assert_eq!(now().await, json!([]), "{kind} 未达到持续时间");
        let start = wait * 2 + 1;
        feed(start, start, &bad);
        let a = now().await;
        assert_eq!(len(&a), 1, "{kind}");
        let worst = if kind == "bias" {
            json!(6.0)
        } else if limit.is_null() {
            Value::Null
        } else {
            json!(bad.as_f64())
        };
        let mut want =
            json!({"id": a[0]["id"], "house": kind, "kind": kind, "zone": 2, "level": level, "t": T + start, "end": null, "worst": worst, "limit": limit, "seen": null});
        assert_eq!(a[0], want);

        feed(start + 1, start + 20, &better);
        feed(start + 21, start + 25, &good);
        assert_eq!(now().await[0]["end"], Value::Null, "{kind} 未达到稳定时间");
        feed(start + 26, start + 26, &good);
        want["end"] = (T + start + 26).into();
        assert_eq!(now().await, json!([want]));
        feed(start + 27, start + 200, &good);
        assert_eq!(now().await, json!([want]));
    }
}

#[tokio::test]
async fn interrupted_condition_restarts_timing() {
    let r = Rig::new().await;
    r.run(0, 29, wet);
    r.run(30, 30, |_| {});
    r.run(31, 60, wet);
    assert!(r.alarms().await.is_empty());
    r.run(61, 61, wet);
    assert_eq!(r.alarms().await[0]["t"], T + 61);
    // 恢复判定同理：正常 4 min 后再次越限，既不判定恢复，也不新增报警
    r.run(62, 66, |_| {});
    r.run(67, 67, wet);
    r.run(68, 72, |_| {});
    assert!(r.alarms().await[0]["end"].is_null());
    r.run(73, 73, |_| {});
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["end"] == T + 73);
}

#[tokio::test]
async fn duplicate_late_or_missing_data_do_not_extend_duration() {
    let r = Rig::new().await;
    for _ in 0..100 {
        r.run(0, 0, wet); // 同一分钟重复发送 100 次
    }
    r.run(1, 20, wet);
    r.run(15, 18, |_| {}); // 迟到数分钟的数据，不得中断正在累计的持续时间
    r.run(21, 29, wet);
    assert!(r.alarms().await.is_empty());
    r.run(30, 30, wet);
    assert_eq!(r.alarms().await.len(), 1);

    r.run(31, 40, |_| {});
    r.run(41, 60, wet);
    r.run(80, 109, wet); // 其间 20 min 无数据，状态未知
    assert_eq!(r.alarms().await.len(), 1);
    r.run(110, 110, wet);
    assert_eq!(r.alarms().await.len(), 2);
}

#[tokio::test]
async fn worst_value_is_recorded() {
    let r = Rig::new().await;
    for (t, rh) in (0..).zip([99.0, 91.0, 92.0].into_iter().chain([91.0; 28]).chain([94.56, 93.0, 96.0, 95.0])) {
        r.run(t, t, |m| humid(m, rh));
    }
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["worst"] == 99.0, "{all:?}"); // 包括触发前 30 min 内的数值
    r.run(40, 40, |m| humid(m, 99.5));
    assert_eq!(r.alarms().await[0]["worst"], 99.5);
}

#[tokio::test]
async fn stale_readings_of_lost_zone_are_ignored() {
    let r = Rig::new().await;
    let lost = |m: &mut Value| {
        wet(m);
        m["zones"][1]["lost"] = 1.into();
    };
    r.run(0, 100, lost);
    let kinds = async || r.alarms().await.iter().map(|a| (a["kind"].as_str().unwrap().to_string(), a["end"].is_null())).collect::<Vec<_>>();
    assert_eq!(kinds().await, [("lost".into(), true)]); // 仅触发通信中断报警

    // 通信恢复后湿度确已越限，触发报警；再次中断时，湿度报警保持不变
    r.run(101, 140, wet);
    assert_eq!(kinds().await, [("wet".into(), true), ("lost".into(), false)]);
    r.run(141, 200, |m| m["zones"][1]["lost"] = 1.into()); // 过期读数处于正常范围
    assert_eq!(kinds().await, [("lost".into(), true), ("wet".into(), true), ("lost".into(), false)]);
    r.run(201, 206, |_| {});
    assert_eq!(kinds().await, [("lost".into(), false), ("wet".into(), false), ("lost".into(), false)]);
}

#[tokio::test]
async fn bias_alarm_requires_reliable_estimate() {
    let r = Rig::new().await;
    let off = |sd: f64| {
        move |m: &mut Value| {
            m["zones"][2]["RH"] = 95.into();
            m["zones"][2]["sd"] = sd.into();
        }
    };
    r.run(0, 60, off(2.0));
    assert!(r.alarms().await.is_empty());
    r.run(61, 61, off(1.99));
    assert_eq!(r.alarms().await[0]["worst"], 10.1);
    // 估计再次变得不可靠时，即使偏差正常也不判定恢复
    r.run(62, 80, |m| m["zones"][2]["sd"] = 3.into());
    assert!(r.alarms().await[0]["end"].is_null());
    r.run(81, 86, |_| {});
    assert_eq!(r.alarms().await[0]["end"], T + 86);
}

#[tokio::test]
async fn backfilled_data_does_not_raise_alarms() {
    let r = Rig::new().await;
    r.run(200, 200, |_| {});
    for t in 0..100 {
        let mut m = state(T + t);
        wet(&mut m);
        m["zones"][0]["lost"] = 1.into();
        r.hear("past", m);
    }
    assert!(r.alarms().await.is_empty());
}

#[tokio::test]
async fn alarms_continue_after_restart_without_duplicates() {
    let r = Rig::new().await;
    r.run(0, 30, wet);
    let first = r.alarms().await;
    let r = r.again();
    r.run(31, 90, wet);
    assert_eq!(r.alarms().await, first);
    r.run(91, 95, |_| {});
    let r = r.again(); // 恢复计时期间重启，重新累计 5 min
    r.run(96, 100, |_| {});
    assert!(r.alarms().await[0]["end"].is_null());
    r.run(101, 101, |_| {});
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["end"] == T + 101 && all[0]["id"] == first[0]["id"]);
}

#[tokio::test]
async fn offline_alarm_uses_real_time() {
    let r = Rig::new().await;
    r.run(0, 0, |_| {});
    r.app.hub.tick(after(3600)); // 在线时不触发离线报警
    r.hear("online/esp32", "0");
    r.app.hub.tick(after(58));
    assert!(r.alarms().await.is_empty());
    for s in [61, 62, 7200] {
        r.app.hub.tick(after(s));
    }
    let all = r.alarms().await;
    assert_eq!(all.len(), 1);
    assert_eq!(all[0], json!({"id": 1, "house": "1", "kind": "offline", "zone": 0, "level": 2, "t": T, "end": null, "worst": null, "limit": null, "seen": null}));

    // 重新上线后，须连续上报数分钟数据才判定恢复
    r.hear("online/esp32", "1");
    r.app.hub.tick(after(7200));
    r.run(50, 53, |_| {});
    r.hear("online/esp32", "0");
    r.app.hub.tick(after(7200)); // 再次离线，沿用原报警
    r.hear("online/esp32", "1");
    r.run(54, 58, |_| {});
    assert!(r.alarms().await[0]["end"].is_null());
    r.run(59, 59, |_| {});
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["end"] == T + 59);
}

#[tokio::test]
async fn short_disconnection_is_not_offline() {
    let r = Rig::new().await;
    r.run(0, 0, |_| {});
    for _ in 0..5 {
        r.hear("online/esp32", "0");
        r.app.hub.tick(after(40));
        r.hear("online/esp32", "1");
        r.app.hub.tick(after(300));
    }
    assert!(r.alarms().await.is_empty());
}

#[tokio::test]
async fn broker_loss_or_silent_restart_counts_as_offline() {
    let r = Rig::new().await;
    r.run(0, 0, |_| {});
    r.app.hub.link(false);
    assert_eq!(r.get("/api/state").await["online"], json!({"esp32": false, "car": false, "sim": false}));
    r.app.hub.tick(after(61));
    assert_eq!(r.alarms().await.len(), 1);

    let r = r.again();
    r.app.hub.tick(after(600));
    assert_eq!(r.alarms().await.len(), 1); // 沿用原报警
    r.hear("online/esp32", "1");
    r.run(1, 6, |_| {});
    let r = r.again();
    r.app.hub.tick(after(58));
    assert_eq!(r.alarms().await.len(), 1);
    r.app.hub.tick(after(61));
    assert_eq!(r.alarms().await.len(), 2);
}

#[tokio::test]
async fn controller_without_data_counts_as_offline() {
    let r = Rig::new().await;
    let online = async || r.get("/api/state").await["online"]["esp32"] == true;
    r.run(0, 0, |_| {});
    r.app.hub.tick(after(3600)); // 仿真可以暂停，不判定离线
    assert!(online().await);

    r.hear("online/sim", "0");
    r.app.hub.tick(after(170));
    assert!(online().await);
    r.app.hub.tick(after(181)); // 在线标记仍为 1，但持续无数据
    assert!(!online().await);
    r.app.hub.tick(after(250));
    assert_eq!(r.alarms().await[0]["kind"], "offline");

    r.run(1, 6, |_| {}); // 恢复上报后自动转为在线，报警随之结束
    assert!(online().await && r.alarms().await[0]["end"] == T + 6);
}

#[tokio::test]
async fn offline_house_without_data_uses_current_time() {
    let r = Rig::new().await;
    r.hear("online/esp32", "0");
    r.app.hub.tick(after(61));
    let t = r.alarms().await[0]["t"].as_u64().unwrap() as u32;
    assert!(t.abs_diff(greenhouse_server::minute_now()) <= 1);
}

#[tokio::test]
async fn new_threshold_applies_to_active_alarms() {
    let r = Rig::new().await;
    let set = async |limit: f64| assert_eq!(r.post("/api/settings", json!({"alarms": {"wet": {"limit": limit}}})).await.0, 200);
    r.run(0, 30, wet);
    set(92.0).await; // 仍然越限，更新为新阈值
    let all = r.alarms().await;
    assert!(all[0]["limit"] == 92.0 && all[0]["end"].is_null());
    assert_eq!(r.post("/api/settings", json!({"alarms": {"wet": {"minutes": 60}}})).await.0, 200); // 仅修改持续时间，不影响未恢复的报警
    assert_eq!(r.alarms().await, all);
    set(95.0).await; // 按新阈值不再越限，立即结束
    assert_eq!(r.alarms().await[0]["end"], T + 30);
    r.run(31, 200, wet);
    assert_eq!(r.alarms().await.len(), 1);

    set(90.0).await; // 改回原阈值，持续时间重新累计
    r.run(201, 260, wet);
    assert_eq!(r.alarms().await.len(), 1);
    r.run(261, 261, wet);
    assert_eq!(r.alarms().await.len(), 2);
}

#[tokio::test]
async fn disabling_a_kind_ends_active_alarms() {
    let r = Rig::new().await;
    let bad = |m: &mut Value| {
        wet(m);
        m["zones"][3]["lost"] = 1.into();
    };
    r.run(0, 30, bad);
    r.hear("online/esp32", "0");
    r.app.hub.tick(after(61));
    assert_eq!(r.alarms().await.len(), 3);
    let off = json!({"alarms": {"wet": {"on": false}, "lost": {"on": false}, "offline": {"on": false}}});
    assert_eq!(r.post("/api/settings", off).await.0, 200);
    assert!(r.alarms().await.iter().all(|a| a["end"] == T + 30));
    r.run(31, 100, bad);
    r.app.hub.tick(after(7200));
    assert_eq!(r.alarms().await.len(), 3);
}

#[tokio::test]
async fn acknowledged_alarm_is_not_repeated_until_recurrence() {
    let r = Rig::new().await;
    r.run(0, 30, wet);
    let w = r.join("测试用户", "operator").await;
    assert_eq!(w.post("/api/alarms/1/seen", json!({})).await.0, 204);
    assert_eq!(r.post("/api/alarms/1/seen", json!({})).await.0, 204); // 重复标记时，处理人仍为首次标记者
    r.run(31, 90, |m| humid(m, 99.0));
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["seen"] == "测试用户" && all[0]["worst"] == 99.0);
    r.run(91, 96, |_| {});
    r.run(97, 127, wet);
    let all = r.alarms().await;
    assert!(all.len() == 2 && all[0]["seen"].is_null() && all[0]["t"] == T + 127 && all[1]["end"] == T + 96);

    assert_eq!(r.post("/api/alarms/99/seen", json!({})).await.0, 404);
    assert_eq!(r.post("/api/alarms/abc/seen", json!({})).await.0, 404);
    r.from("2", "state", state(T));
    assert_eq!(r.post("/api/alarms/2/seen?house=2", json!({})).await.0, 404); // 属于其他大棚
    assert_eq!(w.post("/api/alarms/seen", json!({})).await.0, 204);
    assert!(r.alarms().await.iter().all(|a| a["seen"] == "测试用户"));
}

#[tokio::test]
async fn overview_shows_active_and_unacknowledged_alarms() {
    let r = Rig::new().await;
    let lost = |a: u32| {
        r.run(a, a, |m| m["zones"][0]["lost"] = 1.into());
        r.run(a + 1, a + 6, |_| {});
    };
    let ids = |v: &Value| v.as_array().unwrap().iter().map(|a| a["id"].as_i64().unwrap()).collect::<Vec<_>>();
    let now = async || ids(&r.get("/api/state").await["alarms"]);
    let count = async || r.get("/api/houses").await[0]["alarms"].clone();
    lost(0);
    lost(10);
    r.run(20, 20, |m| m["zones"][0]["lost"] = 1.into());
    assert_eq!((now().await, count().await), (vec![3, 2, 1], json!(3)));
    r.post("/api/alarms/1/seen", json!({})).await; // 已恢复且已处理，不再显示
    r.post("/api/alarms/3/seen", json!({})).await; // 已处理但未恢复，继续显示
    assert_eq!((now().await, count().await), (vec![3, 2], json!(1)));
    assert_eq!(ids(&r.get("/api/alarms?limit=2").await), [3, 2]);
    assert_eq!(ids(&r.get("/api/alarms?limit=2&before=2").await), [1]);
}

#[tokio::test]
async fn resolved_hints_need_no_acknowledgement() {
    let r = Rig::new().await;
    let off = |x: f64| move |m: &mut Value| m["zones"][2]["RH"] = (m["zones"][2]["RHfix"].as_f64().unwrap() + x).into();
    let look = async || (len(&r.get("/api/state").await["alarms"]), r.get("/api/houses").await[0]["alarms"].clone());
    r.run(0, 29, off(6.0));
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["kind"] == "bias" && all[0]["level"] == 0 && all[0]["zone"] == 3, "{all:?}");
    assert_eq!(look().await, (1, json!(1)));
    r.run(30, 40, off(0.8)); // 更换传感器并校准后恢复正常
    let all = r.alarms().await;
    assert!(all.len() == 1 && !all[0]["end"].is_null() && all[0]["seen"].is_null()); // 记录仍可查询
    assert_eq!(look().await, (0, json!(0)));
}

#[tokio::test]
async fn start_end_and_acknowledgement_are_each_pushed_once() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    let mut s = page(&url, &r, "1").await;
    r.run(0, 0, |m| m["zones"][1]["lost"] = 1.into());
    let a = next_of(&mut s, "alarm").await;
    assert!(a["kind"] == "lost" && a["zone"] == 2 && a["end"].is_null() && a["house"] == "1");
    r.post("/api/alarms/seen", json!({})).await;
    assert_eq!(next_of(&mut s, "alarm").await["seen"], "管理员");
    r.run(1, 6, |_| {});
    assert_eq!(next_of(&mut s, "alarm").await["end"], T + 6);
    r.post("/api/alarms/seen", json!({})).await; // 无新增标记，不推送
    r.hear("info", json!({"version": "1.0.0", "chip": "a", "ip": "b", "boot": "power"}));
    assert_eq!(next(&mut s).await["topic"], "info");
}

/// 未恢复的报警数值继续恶化时向网页推送，数值回落时不推送
#[tokio::test]
async fn worsening_is_pushed() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    r.app.hub.receive("2", "state", state(T).to_string().as_bytes(), false);
    let (mut s, mut other) = (page(&url, &r, "1").await, page(&url, &r, "2").await);
    r.run(0, 30, wet); // 93 %RH，第 30 min 触发
    let first = next_of(&mut s, "alarm").await;
    r.run(31, 31, |m| humid(m, 95.5));
    r.run(32, 32, |m| humid(m, 94.0));
    r.run(33, 33, |m| humid(m, 96.0));
    let (a, b) = (next_of(&mut s, "alarm").await, next_of(&mut s, "alarm").await);
    assert!(a["id"] == first["id"] && a["end"].is_null() && b["id"] == first["id"], "{a} {b}");
    assert_eq!((&first["worst"], &a["worst"], &b["worst"]), (&json!(93.0), &json!(95.5), &json!(96.0)));
    assert!(first["worse"].is_null() && a["worse"] == true && b["worse"] == true);
    assert_eq!(r.alarms().await[0]["worst"], 96.0);
    r.run(34, 40, |_| {}); // 正在查看其他大棚的客户端仅收到触发与恢复
    let all = [next_of(&mut other, "alarm").await, next_of(&mut other, "alarm").await];
    assert!(all[0]["worst"] == 93.0 && all[0]["end"].is_null() && all[1]["end"].is_number(), "{all:?}");
}

#[tokio::test]
async fn simulation_restart_rewinds_alarms() {
    let r = Rig::new().await;
    r.run(0, 30, wet); // 第 30 min 触发湿度报警
    r.run(31, 40, |m| {
        wet(m);
        m["zones"][0]["lost"] = 1.into(); // 第 31 min 触发通信中断报警
    });
    r.run(600, 640, wet);
    assert_eq!(r.alarms().await.len(), 2);
    r.run(30, 30, wet); // 回退至第 30 min：此后触发的通信中断报警被删除，湿度报警仍未恢复
    let all = r.alarms().await;
    assert!(all.len() == 1 && all[0]["kind"] == "wet" && all[0]["end"].is_null());
    r.run(31, 36, |_| {});
    assert_eq!(r.alarms().await[0]["end"], T + 36);
    r.run(37, 200, |_| {});
    r.run(33, 33, |_| {}); // 回退至恢复之前，恢复时间不得晚于当前时间
    assert_eq!(r.alarms().await[0]["end"], T + 33);
    r.run(200, 200, |_| {});
    r.run(0, 0, |_| {}); // 回退至起始时间，报警全部清除
    assert!(r.alarms().await.is_empty());
}
