//! 性能测试。cargo 依次运行各测试程序，单独成文件可避免其他测试干扰；文件内的各项由互斥锁保证依次执行
#[path = "server/rig.rs"]
mod rig;

use rig::*;

static TURN: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

/// 直接向数据库写入 31 天、4 个分区的逐分钟数据
fn month(r: &Rig) {
    let n = "WITH n(t) AS (SELECT 0 UNION ALL SELECT t + 1 FROM n WHERE t < 44639)";
    let x = |a: f64, b: f64| format!("round({a} + {b} * abs(random() % 10000) / 10000.0, 2)");
    let (temp, rh, co2, u) = (x(14.0, 6.0), x(75.0, 20.0), x(400.0, 600.0), x(0.0, 1.0));
    r.sql(&format!("{n} INSERT INTO minute SELECT '1', {T} + t, {temp}, {rh}, {co2}, 16.1, 84 FROM n"));
    for zone in 1..=4 {
        r.sql(&format!(
            "INSERT INTO zone_minute SELECT '1', {zone}, t, {temp}, {rh}, {co2}, {rh}, {rh}, {co2}, {u}, {u}, {u}, {u}, {u}, {u}, {u}, {u}, {u}, {temp}, {rh}, {co2}, {rh} FROM minute"
        ));
    }
}

#[tokio::test]
async fn daily_report_for_31_days_is_fast() {
    let _turn = TURN.lock().await;
    let r = Rig::new().await;
    month(&r);
    let day = T / 1440;
    let mut ms = vec![];
    for _ in 0..5 {
        let start = Instant::now();
        let d = r.get(&format!("/api/days?from={day}&to={}", day + 30)).await;
        ms.push(start.elapsed().as_millis());
        assert!(len(&d) == 31 && d[30]["zones"][3]["minutes"] == 1440);
    }
    println!("31 天 × 4 个分区的日报耗时 {ms:?} ms");
    assert!(ms.iter().min().unwrap() < &300);
}

#[tokio::test]
async fn export_of_31_days_is_streamed() {
    let _turn = TURN.lock().await;
    let r = Rig::new().await;
    month(&r);
    let start = Instant::now();
    let a = r.ask("GET", &format!("/api/export?from={T}&to={}", T + 44639), "").await;
    let (mut parts, mut most, mut all, mut lines) = (0, 0, 0, 0);
    let mut s = a.into_body().into_data_stream();
    while let Some(b) = s.next().await {
        let b = b.unwrap();
        (parts, most, all) = (parts + 1, most.max(b.len()), all + b.len());
        lines += b.iter().filter(|c| **c == b'\n').count();
    }
    println!("导出 31 天：{:.1} MB，分 {parts} 块发送，单块最大 {:.1} MB，耗时 {} ms", all as f64 / 1e6, most as f64 / 1e6, start.elapsed().as_millis());
    assert!(lines == 1 + 44640 * 4 && parts == 32 && most < 2_000_000);
}

#[tokio::test]
async fn stores_3000_messages_per_second() {
    let _turn = TURN.lock().await;
    let r = Rig::new().await;
    let all: Vec<_> = (0..8000).map(|t| (state(T + t).to_string(), truth(T + t).to_string())).collect();
    let start = Instant::now();
    for (a, b) in &all {
        r.app.hub.receive("1", "state", a.as_bytes(), false);
        r.app.hub.receive("1", "truth", b.as_bytes(), false);
    }
    let rate = 16000.0 / start.elapsed().as_secs_f64();
    println!("写入速度 {rate:.0} 条/s（state 与 truth 各半）");
    assert!(rate > 3000.0);
}

#[tokio::test]
async fn queries_do_not_block_writes() {
    let _turn = TURN.lock().await;
    let r = Rig::new().await;
    month(&r);
    let (app, stop) = (r.app.clone(), Arc::new(AtomicBool::new(false)));
    let s = stop.clone();
    let work = std::thread::spawn(move || {
        let (mut n, mut worst) = (0, Duration::ZERO);
        while !s.load(SeqCst) {
            let start = Instant::now();
            app.hub.receive("1", "state", state(T + 50_000 + n).to_string().as_bytes(), false);
            (n, worst) = (n + 1, worst.max(start.elapsed()));
        }
        (n, worst)
    });
    let start = Instant::now();
    let day = T / 1440;
    let (days, export) = (format!("/api/days?from={day}&to={}", day + 30), format!("/api/export?from={T}&to={}", T + 44639));
    for _ in 0..3 {
        let all = futures_util::future::join_all((0..16).map(async |i| {
            let path = match i % 8 {
                0 => days.as_str(),
                1 => export.as_str(),
                2 => "/api/houses",
                _ => "/api/state",
            };
            to_bytes(r.ask("GET", path, "").await.into_body(), usize::MAX).await.unwrap().len()
        }));
        assert!(all.await.into_iter().all(|n| n > 0));
    }
    stop.store(true, SeqCst);
    let (n, worst) = work.join().unwrap();
    println!("查询日报与导出期间写入 {:.0} 条/s，单条最长 {} ms", n as f64 / start.elapsed().as_secs_f64(), worst.as_millis());
    assert!(n > 300); // 查询期间写入未被阻塞
}
