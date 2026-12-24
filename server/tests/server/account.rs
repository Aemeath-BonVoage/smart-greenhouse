//! 账号、角色与访问权限
use crate::rig::*;

#[tokio::test]
async fn first_account_is_owner_and_created_only_once() {
    let r = Rig::new().await;
    assert_eq!(r.get("/api/setup").await, json!({"needed": false}));
    assert_eq!(r.post("/api/setup", json!({"name": "其他用户", "password": "12345678"})).await.0, 409);
    assert_eq!(r.get("/api/me").await, json!({"name": "管理员", "role": "owner"}));
    let hash = r.app.store.account("管理员").unwrap().unwrap().0;
    assert!(hash.starts_with("$2") && !hash.contains("12345678"));
}

#[tokio::test]
async fn concurrent_setup_creates_one_account() {
    let r = Rig::new().await;
    r.sql("DELETE FROM account");
    let all = futures_util::future::join_all((0..8).map(|i| {
        let app = r.app.clone();
        tokio::task::spawn_blocking(move || app.auth.setup(&format!("用户{i}"), "12345678").is_ok())
    }));
    assert_eq!(all.await.into_iter().filter(|x| *x.as_ref().unwrap()).count(), 1);
}

#[tokio::test]
async fn invalid_name_or_password_is_rejected() {
    let r = Rig::new().await;
    r.sql("DELETE FROM account");
    let (long, wide) = ("长".repeat(21), "密".repeat(25));
    let ok = "12345678";
    for (name, password) in [("", ok), ("  ", ok), ("a", "1234567"), (&long, ok), ("a", &wide), ("a/b", ok), ("..", ok), ("a\nb", ok), ("a?b", ok), ("a\u{200b}b", ok)] {
        assert_eq!(r.post("/api/setup", json!({"name": name, "password": password})).await.0, 400, "{name:?} {password}");
    }
    assert_eq!(r.post("/api/setup", json!({})).await.0, 400);
    assert_eq!(r.get("/api/setup").await, json!({"needed": true}));
    assert_eq!(r.post("/api/setup", json!({"name": " 测试 用户-2.0@大棚 ", "password": ok})).await.1["name"], "测试 用户-2.0@大棚");
}

/// 以各种角色访问每个接口。请求内容均为无效数据，通过权限检查的请求返回其他状态码，不会实际修改数据
#[tokio::test]
async fn every_endpoint_enforces_its_role() {
    let owner = Rig::new().await;
    owner.run(0, 0, |_| {});
    let (operator, viewer) = (owner.join("测试用户", "operator").await, owner.join("访客", "viewer").await);
    let mut stranger = owner.enter("管理员", "12345678").await;
    stranger.token = "x".into();
    let day = T / 1440;
    let all = [
        ("GET", "/api/me", "viewer"),
        ("POST", "/api/password", "viewer"),
        ("GET", "/api/houses", "viewer"),
        ("GET", "/api/state", "viewer"),
        ("GET", &format!("/api/history?zone=1&from={T}&to={T}"), "viewer"),
        ("GET", &format!("/api/days?from={day}&to={day}"), "viewer"),
        ("GET", &format!("/api/export?from={T}&to={T}"), "viewer"),
        ("GET", "/api/events", "viewer"),
        ("GET", "/api/alarms", "viewer"),
        ("GET", "/api/settings", "viewer"),
        ("GET", "/api/notes", "viewer"),
        ("GET", "/api/commands", "viewer"),
        ("GET", "/api/firmware", "viewer"),
        ("POST", "/api/alarms/9/seen", "operator"),
        ("POST", "/api/alarms/seen", "operator"),
        ("POST", "/api/notes", "operator"),
        ("DELETE", "/api/notes/9", "operator"),
        ("POST", "/api/commands", "operator"),
        ("POST", "/api/sim", "operator"),
        ("GET", "/api/members", "owner"),
        ("POST", "/api/members", "owner"),
        ("POST", "/api/members/x", "owner"),
        ("DELETE", "/api/members/x", "owner"),
        ("DELETE", "/api/houses/x", "owner"),
        ("POST", "/api/settings", "owner"),
        ("POST", "/api/notify/test", "owner"),
        ("POST", "/api/firmware", "owner"),
        ("POST", "/api/logout", "viewer"),
    ];
    let rank = |role: &str| ["viewer", "operator", "owner"].iter().position(|x| *x == role).unwrap();
    for (method, path, least) in all {
        assert_eq!(stranger.call(method, path, "[]").await.0, 401, "未登录 {method} {path}");
        for (who, role) in [(&viewer, "viewer"), (&operator, "operator"), (&owner, "owner")] {
            let (code, m) = who.call(method, path, "[]").await;
            if rank(role) < rank(least) {
                assert!(code == 403 && m["why"].is_string(), "{role} {method} {path} {code}");
            } else {
                assert!(![401, 403, 404, 405, 500].contains(&code) || path.contains('9') || path.ends_with('x'), "{role} {method} {path} {code} {m}");
                assert_ne!(code, 403, "{role} {method} {path}");
            }
        }
    }
    assert!(owner.sent().is_empty());
    for path in ["/api/health", "/api/setup"] {
        assert_eq!(stranger.call("GET", path, "").await.0, 200, "{path}");
    }
}

#[tokio::test]
async fn only_owner_can_start_update() {
    let r = Rig::new().await;
    let w = r.join("测试用户", "operator").await;
    assert_eq!(w.post("/api/commands", json!({"type": "update"})).await.0, 403);
    assert_eq!(r.post("/api/commands", json!({"type": "update"})).await.0, 409); // 通过权限检查，但尚未上传固件
}

#[tokio::test]
async fn logout_revokes_token() {
    let r = Rig::new().await;
    assert_eq!(r.post("/api/logout", json!({})).await.0, 204);
    assert_eq!(r.call("GET", "/api/me", "").await.0, 401);
}

#[tokio::test]
async fn token_expires_after_seven_idle_days() {
    let r = Rig::new().await;
    for _ in 0..2 {
        r.sql("UPDATE login SET used = used - 6 * 86400");
        r.get("/api/me").await; // 使用后自动续期
    }
    r.sql("UPDATE login SET used = used - 8 * 86400");
    assert_eq!(r.call("GET", "/api/me", "").await.0, 401);
}

#[tokio::test]
async fn five_failures_lock_the_account() {
    let r = Rig::new().await;
    let enter = |name: &str, password: &str| json!({"name": name, "password": password});
    for _ in 0..5 {
        assert_eq!(r.post("/api/login", enter("管理员", "wrong")).await.0, 401);
    }
    assert_eq!(r.post("/api/login", enter("管理员", "12345678")).await.0, 429);
    assert_eq!(r.post("/api/password", json!({"old": "12345678", "new": "abcdefgh"})).await.0, 429); // 修改密码接口共用失败计数
    assert_eq!(r.post("/api/login", enter("不存在的用户", "12345678")).await.0, 401); // 不影响其他用户名
    r.get("/api/me").await; // 已有登录不受影响
}

#[tokio::test]
async fn successful_login_resets_failure_count() {
    let r = Rig::new().await;
    for _ in 0..3 {
        for _ in 0..4 {
            assert_eq!(r.post("/api/login", json!({"name": "管理员", "password": "wrong"})).await.0, 401);
        }
        let (code, me) = r.post("/api/login", json!({"name": " 管理员 ", "password": "12345678"})).await;
        assert!(code == 200 && me["name"] == "管理员" && me["role"] == "owner" && me["token"].as_str().unwrap().len() == 43);
    }
}

#[tokio::test]
async fn member_management() {
    let r = Rig::new().await;
    r.join("测试用户", "operator").await;
    assert_eq!(r.post("/api/members", json!({"name": "测试用户", "password": "12345678", "role": "viewer"})).await.0, 409);
    for bad in [
        json!({"name": "a", "password": "123", "role": "viewer"}),
        json!({"name": "a", "password": "12345678", "role": "king"}),
        json!({"name": "a", "password": "12345678", "x": 1}),
    ] {
        assert_eq!(r.post("/api/members", bad).await.0, 400);
    }
    assert_eq!(r.post("/api/members", json!({"name": "未登录用户", "password": "12345678", "role": "viewer"})).await.0, 204);
    let all = r.get("/api/members").await;
    assert_eq!(
        all.as_array().unwrap().iter().map(|m| (m["name"].as_str().unwrap(), m["role"].as_str().unwrap())).collect::<Vec<_>>(),
        [("管理员", "owner"), ("测试用户", "operator"), ("未登录用户", "viewer")]
    );
    assert!(all[2]["last"].is_null() && !all.to_string().contains("$2"));
    let last = chrono::DateTime::parse_from_rfc3339(all[1]["last"].as_str().unwrap()).unwrap();
    assert!((chrono::Utc::now() - last.to_utc()).num_seconds() < 60);

    let li = "/api/members/%E6%B5%8B%E8%AF%95%E7%94%A8%E6%88%B7"; // URL 中的中文用户名须进行百分号编码
    assert_eq!(r.post(li, json!({"role": "viewer"})).await.0, 204);
    assert_eq!(r.post(li, json!({"password": "abcdefgh"})).await.0, 204);
    assert_eq!(r.enter("测试用户", "abcdefgh").await.get("/api/me").await["role"], "viewer");
    assert_eq!(r.post(li, json!({})).await.0, 400);
    assert_eq!(r.post(li, json!({"role": "owner", "password": "12345678"})).await.0, 400); // 每次只允许修改一项，便于记录
    assert_eq!(r.post(li, json!({"password": "short"})).await.0, 400);
    assert_eq!(r.post("/api/members/x", json!({"role": "viewer"})).await.0, 404);
    assert_eq!(r.delete("/api/members/x").await.0, 404);
    assert_eq!(r.delete(li).await.0, 204);
    assert_eq!(r.post("/api/login", json!({"name": "测试用户", "password": "abcdefgh"})).await.0, 401);

    let log = r.get("/api/commands").await;
    let did: Vec<_> = log.as_array().unwrap().iter().rev().map(|c| c["command"].clone()).collect();
    assert_eq!(did[0], json!({"type": "member", "do": "add", "name": "测试用户", "role": "operator"}));
    assert_eq!(
        did[2..],
        [
            json!({"type": "member", "do": "role", "name": "测试用户", "role": "viewer"}),
            json!({"type": "member", "do": "password", "name": "测试用户"}),
            json!({"type": "member", "do": "remove", "name": "测试用户"})
        ]
    );
    assert!(log[0]["who"] == "管理员" && log[0]["ok"] == true && !log.to_string().contains("abcdefgh"));
}

#[tokio::test]
async fn changing_a_member_revokes_their_sessions() {
    let r = Rig::new().await;
    let url = listen(&r).await;
    let mut mine = page(&url, &r, "1").await;
    r.join("测试用户", "operator").await;
    for (method, change) in [("POST", json!({"role": "viewer"})), ("POST", json!({"password": "12345678"})), ("DELETE", json!({}))] {
        let li = r.enter("测试用户", "12345678").await;
        let mut his = page(&url, &li, "1").await;
        assert_eq!(r.call(method, "/api/members/%E6%B5%8B%E8%AF%95%E7%94%A8%E6%88%B7", change.to_string()).await.0, 204);
        assert_eq!(li.call("GET", "/api/me", "").await.0, 401, "{method} {change}");
        while next(&mut his).await != 4401 {}
    }
    assert_eq!(next_of(&mut mine, "command").await["command"]["do"], "add"); // 其他用户的连接不受影响
    r.get("/api/me").await;
}

#[tokio::test]
async fn changing_own_password_revokes_other_sessions() {
    let r = Rig::new().await;
    let there = r.enter("管理员", "12345678").await;
    let url = listen(&r).await;
    let (mut a, mut b) = (page(&url, &r, "1").await, page(&url, &there, "1").await);
    assert_eq!(r.post("/api/password", json!({"old": "wrong", "new": "abcdefgh"})).await.0, 400); // 不得返回 401，否则客户端会视为登录失效
    assert_eq!(r.post("/api/password", json!({"old": "12345678", "new": "short"})).await.0, 400);
    assert_eq!(r.post("/api/password", json!({"old": "12345678", "new": "abcdefgh"})).await.0, 204);
    r.get("/api/me").await;
    assert_eq!(there.call("GET", "/api/me", "").await.0, 401);
    assert_eq!(next(&mut b).await, 4401);
    r.run(0, 0, |_| {});
    assert_eq!(next_of(&mut a, "state").await["t"], T);
    r.enter("管理员", "abcdefgh").await;
}

#[tokio::test]
async fn at_least_one_owner_remains() {
    let r = Rig::new().await;
    let me = "/api/members/%E7%AE%A1%E7%90%86%E5%91%98";
    assert_eq!(r.delete(me).await.0, 400); // 不能删除当前登录的账号
    assert_eq!(r.post(me, json!({"role": "viewer"})).await.0, 409);
    assert_eq!(r.get("/api/me").await["role"], "owner");
    assert_eq!(r.app.auth.remove("管理员").unwrap_err().0, 409);

    // 两名管理员同时将对方降级或删除，只能有一个成功
    r.join("测试用户", "owner").await;
    for i in 0..60 {
        r.sql("INSERT OR IGNORE INTO account (name, password, role) VALUES ('管理员', '', 'owner'), ('测试用户', '', 'owner')");
        r.sql("UPDATE account SET role = 'owner'");
        let go = Arc::new(std::sync::Barrier::new(2));
        let both = ["管理员", "测试用户"].map(|name| {
            let (app, go) = (r.app.clone(), go.clone());
            std::thread::spawn(move || {
                go.wait();
                if i % 2 == 0 { app.auth.edit(name, Some(greenhouse_server::auth::Role::Viewer), None) } else { app.auth.remove(name) }.is_ok()
            })
        });
        assert_eq!(both.map(|t| t.join().unwrap()).iter().filter(|x| **x).count(), 1);
    }
}

#[tokio::test]
async fn login_fails_if_account_changes_during_verification() {
    let r = Rig::new().await;
    let hash = r.app.store.account("管理员").unwrap().unwrap().0;
    assert!(r.app.store.enter("a", "管理员", &hash, 100, 0).unwrap());
    assert!(!r.app.store.enter("b", "管理员", "旧哈希", 100, 0).unwrap());
    assert!(!r.app.store.enter("c", "不存在的用户", &hash, 100, 0).unwrap());
}

#[tokio::test]
async fn reset_issues_a_new_password() {
    let r = Rig::new().await;
    let password = r.app.auth.reset("管理员").unwrap();
    assert!(password.len() == 10 && r.call("GET", "/api/me", "").await.0 == 401); // 原有登录全部失效
    assert_eq!(r.post("/api/login", json!({"name": "管理员", "password": "12345678"})).await.0, 401);
    assert_eq!(r.enter("管理员", &password).await.get("/api/me").await["role"], "owner");
    assert_eq!(r.app.auth.reset("用户1").unwrap_err().1, "账号“用户1”不存在，现有账号：管理员");
}
