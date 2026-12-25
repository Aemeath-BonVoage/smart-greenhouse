//! 运行维护：备份、清理、数据库升级与响应头
use crate::rig::*;
use greenhouse_server::{store::upgrade, upkeep};

fn open_error(folder: &Path) -> String {
    Store::open(&folder.join("greenhouse.db")).err().unwrap().to_string()
}

#[tokio::test]
async fn daily_backup_keeps_seven_copies() {
    let r = Rig::new().await;
    r.run(0, 9, |_| {});
    let backup = r.folder.join("backup");
    std::fs::create_dir_all(&backup).unwrap();
    for name in (1..=9).map(|d| format!("greenhouse-2020-01-0{d}.db")).chain(["greenhouse-2020-01-01-人工备份.db".into(), "照片.jpg".into(), "greenhouse.part".into()])
    {
        std::fs::write(backup.join(name), "旧备份").unwrap();
    }
    upkeep::backup(&r.app.store).unwrap();
    let names = || {
        let mut all: Vec<_> = std::fs::read_dir(&backup).unwrap().map(|f| f.unwrap().file_name().into_string().unwrap()).collect();
        all.sort();
        all
    };
    let today = format!("greenhouse-{}.db", chrono::Local::now().format("%Y-%m-%d"));
    let mut want: Vec<String> = (4..=9).map(|d| format!("greenhouse-2020-01-0{d}.db")).collect();
    want.insert(0, "greenhouse-2020-01-01-人工备份.db".into()); // 人工放入的文件保留
    want.extend([today.clone(), "照片.jpg".into()]);
    assert_eq!(names(), want);

    // 当天的备份已存在，不重复生成
    r.run(10, 10, |_| {});
    let size = std::fs::metadata(backup.join(&today)).unwrap().modified().unwrap();
    upkeep::backup(&r.app.store).unwrap();
    assert_eq!(std::fs::metadata(backup.join(&today)).unwrap().modified().unwrap(), size);

    // 备份文件可直接使用
    let other = r.folder.join("恢复环境");
    std::fs::create_dir_all(&other).unwrap();
    std::fs::copy(backup.join(&today), other.join("greenhouse.db")).unwrap();
    let mut b = Rig::open(other, None);
    b.token = r.token.clone();
    assert_eq!(b.get("/api/state").await["state"]["t"], T + 9);
    assert_eq!(len(&b.get(&format!("/api/history?zone=4&from=0&to={}", T + 99)).await["t"]), 10);
}

#[tokio::test]
async fn flushed_data_is_readable_without_wal() {
    let r = Rig::new().await;
    r.run(0, 9, |_| {});
    r.app.store.flush().unwrap();
    let other = r.folder.join("仅主文件");
    std::fs::create_dir_all(&other).unwrap();
    std::fs::copy(r.folder.join("greenhouse.db"), other.join("greenhouse.db")).unwrap();
    let mut b = Rig::open(other, None);
    b.token = r.token.clone();
    assert_eq!(b.get("/api/state").await["state"]["t"], T + 9);
}

#[tokio::test]
async fn expired_minute_data_is_removed() {
    let r = Rig::new().await;
    let now = greenhouse_server::minute_now();
    let (start, end) = (now - 8 * 1440, now + 1440); // 两座大棚的控制器时间均比服务器时钟快一天
    r.from("2", "online/esp32", "1");
    for t in (start..=end).step_by(5) {
        r.hear("past", state(t));
        r.hear("truth", truth(t));
        r.from("2", "past", state(t));
    }
    r.hear("state", state(end));
    r.from("2", "state", state(end));
    r.hear("event", json!({"t": start, "type": "lost", "zone": 1}));
    r.post("/api/notes", json!({"zone": 0, "kind": "water", "t": start})).await;
    let from = async |house: u32| {
        let h = r.get(&format!("/api/history?house={house}&zone=1&from=0&to={end}")).await;
        h["t"][0].as_u64().unwrap() as u32
    };
    upkeep::trim(&r.app.store, &r.app.hub, 4000).unwrap(); // 未超过保留期限，全部保留
    assert!(from(1).await <= start && from(2).await <= start + 5);

    // 1 号为仿真大棚，以仿真时间为准；2 号为非仿真大棚，以服务器时钟为准，不受控制器时间影响
    upkeep::trim(&r.app.store, &r.app.hub, 3).unwrap();
    assert!(from(1).await.abs_diff(end - 3 * 1440) <= 10);
    assert!(from(2).await.abs_diff(now - 3 * 1440) <= 10);
}

#[tokio::test]
async fn trimming_does_not_block_writes() {
    let r = Rig::new().await;
    let now = greenhouse_server::minute_now();
    r.sql(&format!("WITH n(t) AS (SELECT 0 UNION ALL SELECT t + 1 FROM n WHERE t < 144000) INSERT INTO minute (house, t) SELECT '1', {now} - 200000 + t FROM n"));
    for zone in 1..=4 {
        r.sql(&format!("INSERT INTO zone_minute (house, zone, t, temp, heat) SELECT '1', {zone}, t, 16.5, 0.5 FROM minute"));
    }
    let (store, hub) = (r.app.store.clone(), r.app.hub.clone());
    let work = std::thread::spawn(move || upkeep::trim(&store, &hub, 1).unwrap());
    let (mut worst, mut n) = (Duration::ZERO, 0);
    while !work.is_finished() {
        let start = Instant::now();
        r.hear("state", state(now + n));
        worst = worst.max(start.elapsed());
        n += 1;
        tokio::time::sleep(Duration::from_millis(2)).await;
    }
    work.join().unwrap();
    println!("清理 100 天历史数据期间写入 {n} 条，单条最长 {} ms", worst.as_millis());
    assert!(n > 50 && worst < Duration::from_secs(2)); // 若一次性删除全部数据，期间将无法写入
    let count: u32 = rusqlite::Connection::open(r.folder.join("greenhouse.db")).unwrap().query_row("SELECT COUNT(*) FROM zone_minute", [], |r| r.get(0)).unwrap();
    assert_eq!(count, n * 4);
}

#[test]
fn upgrade_runs_pending_steps_and_rolls_back_on_failure() {
    let mut db = rusqlite::Connection::open_in_memory().unwrap();
    let steps = ["CREATE TABLE a (x)", "ALTER TABLE a ADD y", "UPDATE a SET y = x + 1"];
    upgrade(&mut db, &steps[..1]).unwrap();
    db.execute("INSERT INTO a VALUES (1)", []).unwrap();
    upgrade(&mut db, &steps[..1]).unwrap(); // 已为最新版本，不执行任何步骤
    assert!(upgrade(&mut db, &[steps[0], steps[1], "无效语句"]).is_err());
    let at = |db: &rusqlite::Connection| db.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0)).unwrap();
    assert_eq!(at(&db), 2);
    upgrade(&mut db, &steps).unwrap();
    assert_eq!((at(&db), db.query_row("SELECT x, y FROM a", [], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?))).unwrap()), (3, (1, 2)));
}

#[tokio::test]
async fn unsupported_database_reports_reason() {
    let r = Rig::new().await;
    r.sql("PRAGMA user_version = 99");
    assert!(open_error(&r.folder).contains("更高版本的后端"));
    r.sql("PRAGMA user_version = 0"); // 早期格式的数据库未记录版本号
    assert!(open_error(&r.folder).contains("格式过旧"));

    let other = r.folder.join("已损坏");
    std::fs::create_dir_all(&other).unwrap();
    std::fs::write(other.join("greenhouse.db"), "非数据库内容".repeat(1000)).unwrap();
    open_error(&other);
}

#[tokio::test]
async fn health_check_and_response_headers() {
    let mut r = Rig::new().await;
    r.token.clear(); // 无需登录
    let m = r.get("/api/health").await;
    assert!(m["version"] == env!("CARGO_PKG_VERSION") && m["up"].is_u64() && m["mqtt"] == true);
    r.app.hub.link(false);
    assert_eq!(r.get("/api/health").await["mqtt"], false);
    for (method, path, code) in
        [("GET", "/api/health", 200), ("GET", "/api/me", 401), ("GET", "/api/无效", 404), ("PUT", "/api/me", 405), ("GET", "/无效.js", 404), ("GET", "/firmware/x", 404)]
    {
        let a = r.ask(method, &path.replace("无效", "%E6"), "").await;
        assert_eq!(a.status().as_u16(), code, "{path}");
        let h = a.headers();
        assert!(h["x-content-type-options"] == "nosniff" && h["x-frame-options"] == "DENY" && h["referrer-policy"] == "no-referrer", "{path}");
        assert_eq!(h["cache-control"], "no-cache", "{path}");
        if path.starts_with("/api") && code >= 400 {
            assert!(r.call(method, &path.replace("无效", "%E6"), "").await.1["why"].is_string(), "{path}");
        }
    }
}

#[tokio::test]
async fn cross_origin_requests_are_allowed() {
    let r = Rig::new().await;
    let q = Request::options("/api/members/x").header("Origin", "https://localhost").header("Access-Control-Request-Method", "DELETE");
    let a = r.web.clone().oneshot(q.header("Access-Control-Request-Headers", "authorization,content-type").body(Body::empty()).unwrap()).await.unwrap();
    let h = a.headers();
    assert_eq!((a.status().as_u16(), &h["access-control-allow-origin"]), (200, &"*".parse().unwrap()));
    assert!(h["access-control-allow-methods"].to_str().unwrap().contains("DELETE") && h["access-control-allow-headers"].to_str().unwrap().contains("authorization"));
}
