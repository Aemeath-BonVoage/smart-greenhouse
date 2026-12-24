//! 大棚资料与报警设置
use crate::rig::*;

const WECOM: &str = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=secret";

#[tokio::test]
async fn new_house_uses_default_settings() {
    let r = Rig::new().await;
    let zones: Vec<_> = (1..=4).map(|z| json!({"name": format!("{z} 区"), "crop": "", "since": ""})).collect();
    assert_eq!(
        r.get("/api/settings").await,
        json!({"name": "1 号大棚", "area": 384.0, "zones": zones,
            "rated": {"heat": 220.0, "lamp": 60.0, "co2": 10.8, "drip": 3.0, "mist": 0.25},
            "alarms": {
                "cold": {"on": true, "limit": 10.0, "minutes": 10}, "hot": {"on": true, "limit": 33.0, "minutes": 10},
                "wet": {"on": true, "limit": 90.0, "minutes": 30}, "co2": {"on": true, "limit": 1500.0, "minutes": 10},
                "dry": {"on": true, "limit": 60.0, "minutes": 30}, "bias": {"on": true, "limit": 5.0, "minutes": 0},
                "lost": {"on": true}, "guard": {"on": true}, "offline": {"on": true, "minutes": 1},
            },
            "notify": {"to": "none", "url": ""}})
    );
    r.from("bei-2", "online/esp32", "1");
    assert_eq!(r.get("/api/settings?house=bei-2").await["name"], "大棚 bei-2");
}

#[tokio::test]
async fn partial_update_is_merged_and_persistent() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    let mut s = page(&url, &r, "1").await;
    let old = r.get("/api/settings").await;
    let zones = json!([{"name": "育苗区"}, {}, {"crop": " 生菜 ", "since": "2026-12-01"}, {}]);
    let patch = json!({"name": "示范大棚", "zones": zones, "rated": {"co2": 0}, "alarms": {"wet": {"limit": 88}, "hot": {"on": false}}});
    let (code, new) = r.post("/api/settings", patch.clone()).await;
    let mut want = old;
    want["name"] = "示范大棚".into();
    want["zones"][0]["name"] = "育苗区".into();
    want["zones"][2]["crop"] = "生菜".into();
    want["zones"][2]["since"] = "2026-12-01".into();
    want["rated"]["co2"] = 0.0.into();
    want["alarms"]["wet"]["limit"] = 88.0.into();
    want["alarms"]["hot"]["on"] = false.into();
    assert_eq!((code, &new), (200, &want));
    assert_eq!(r.get("/api/houses").await[0]["name"], "示范大棚");

    let mut open = want.clone();
    open.as_object_mut().unwrap().remove("notify");
    assert_eq!(next(&mut s).await, json!({"topic": "settings", "house": "1", "data": open}));
    let mut did = patch.clone();
    did["type"] = "settings".into();
    assert_eq!(next(&mut s).await["data"]["command"], did);
    assert_eq!(r.post("/api/settings", patch).await.0, 200); // 内容未变化，不新增操作记录
    assert_eq!(len(&r.get("/api/commands").await), 1);
    assert_eq!(r.again().get("/api/settings").await, want);
}

#[tokio::test]
async fn invalid_update_is_rejected_entirely() {
    let r = Rig::new().await;
    let old = r.get("/api/settings").await;
    let alarm = |kind: &str, rule: Value| json!({"alarms": {kind: rule}});
    let long = "长".repeat(21);
    for bad in [
        json!([]),
        json!("x"),
        json!({"nmae": "字段名错误"}),
        json!({"name": ""}),
        json!({"name": "  "}),
        json!({"name": long}),
        json!({"name": "两\n行"}),
        json!({"name": null}),
        json!({"area": 0}),
        json!({"area": "384"}),
        json!({"area": 1e9}),
        json!({"rated": {"heat": -1}}),
        json!({"rated": {"wind": 1}}),
        json!({"zones": []}),
        json!({"zones": [{}, {}, {}]}),
        json!({"zones": [{"name": ""}, {}, {}, {}]}),
        json!({"zones": [{"crop": long}, {}, {}, {}]}),
        json!({"zones": [{"since": "昨天"}, {}, {}, {}]}),
        json!({"zones": [{"since": "2026-02-30"}, {}, {}, {}]}),
        json!({"zones": [{"x": 1}, {}, {}, {}]}),
        alarm("cold", json!({"limit": 40})),
        alarm("cold", json!({"limit": 25, "x": 1})),
        alarm("hot", json!({"limit": 5})),
        alarm("wet", json!({"limit": 101})),
        alarm("wet", json!({"limit": null})),
        alarm("co2", json!({"limit": 10})),
        alarm("dry", json!({"limit": -1})),
        alarm("bias", json!({"limit": 0})),
        alarm("wet", json!({"minutes": -1})),
        alarm("wet", json!({"minutes": 1.5})),
        alarm("wet", json!({"minutes": 1441})),
        alarm("wet", json!({"on": "yes"})),
        alarm("wet", Value::Null),
        alarm("lost", json!({"limit": 1})),
        alarm("guard", json!({"minutes": 1})),
        alarm("offline", json!({"minutes": 0})),
        alarm("offline", json!({"minutes": null})),
        alarm("fire", json!({"on": true})),
        json!({"alarms": {"cold": {"limit": 20}, "hot": {"limit": 18}}}), // 低温阈值高于高温阈值
        json!({"name": "有效名称", "area": -1}),
    ] {
        let (code, m) = r.post("/api/settings", bad.clone()).await;
        assert!(code == 400 && m["why"].is_string(), "{bad} {code} {m}");
    }
    assert_eq!(r.get("/api/settings").await, old);
    assert_eq!(r.get("/api/commands").await, json!([]));
}

#[tokio::test]
async fn robot_url_is_visible_to_owner_only() {
    let r = Rig::new().await;
    let w = r.join("测试用户", "operator").await;
    let url = listen(&r).await;
    let mut s = page(&url, &w, "1").await;
    let (code, new) = r.post("/api/settings", json!({"name": "示范大棚", "notify": {"to": "wecom", "url": WECOM}})).await;
    assert!(code == 200 && new["notify"]["url"] == WECOM);
    assert_eq!(r.get("/api/settings").await["notify"]["url"], WECOM);
    let seen = [w.get("/api/settings").await, w.get("/api/commands").await, w.get("/api/houses").await, next(&mut s).await, next(&mut s).await];
    for x in &seen {
        assert!(!x.to_string().contains("key=secret"), "{x}");
    }
    assert!(seen[0]["notify"].is_null() && seen[1][0]["command"]["notify"] == json!({"to": "wecom"})); // 仅体现有修改，不包含地址
}

#[tokio::test]
async fn robot_url_must_be_an_official_address() {
    let r = Rig::new().await;
    let set = async |to: &str, url: &str| r.post("/api/settings", json!({"notify": {"to": to, "url": url}})).await.0;
    for (to, url) in [("wecom", WECOM), ("dingtalk", "https://oapi.dingtalk.com/robot/send?access_token=a"), ("feishu", "https://open.feishu.cn/open-apis/bot/v2/hook/a")]
    {
        assert_eq!(set(to, url).await, 200, "{url}");
    }
    for url in [
        "",
        "http://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=a",
        "https://qyapi.weixin.qq.com",
        "https://qyapi.weixin.qq.com/",
        "https://qyapi.weixin.qq.com.evil.com/a",
        "https://qyapi.weixin.qq.com@evil.com/a",
        "https://qyapi.weixin.qq.com:8443/a",
        "https://evil.com/https://qyapi.weixin.qq.com/a",
        "https://qyapi.weixin.qq.com/a b",
        "https://qyapi.weixin.qq.com/a\r\nHost: x",
        "https://oapi.dingtalk.com/robot/send?access_token=a", // 属于其他平台
        "http://127.0.0.1/a",
        "http://192.168.1.1/a",
        "file:///c:/windows",
    ] {
        assert_eq!(set("wecom", url).await, 400, "{url:?}");
    }
    assert_eq!(set("email", WECOM).await, 400);
    assert_eq!(set("none", "任意内容").await, 200); // 停用推送时清除地址
    assert_eq!(r.get("/api/settings").await["notify"], json!({"to": "none", "url": ""}));
}

#[tokio::test]
async fn damaged_settings_fall_back_to_defaults() {
    let r = Rig::new().await;
    r.sql("UPDATE house SET settings = '{格式错误'");
    assert_eq!(r.again().get("/api/settings").await["name"], "1 号大棚");
    r.sql(r#"UPDATE house SET settings = '{"name": "旧版记录", "alarms": {"wet": {"limit": 85}}}'"#); // 旧记录缺少后续新增的字段
    let s = r.again().get("/api/settings").await;
    assert!(s["name"] == "旧版记录" && s["alarms"]["wet"] == json!({"on": true, "limit": 85.0, "minutes": 30}) && s["area"] == 384.0);
}
