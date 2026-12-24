use axum::serve::ListenerExt;
use greenhouse_server::{api, auth::Auth, calm, hub::Hub, log, mqtt, notify::Notify, store::Store, upkeep};
use std::error::Error;
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::net::TcpListener;

const HELP: &str = "智慧大棚后端

    --address 127.0.0.1             仅本机访问；允许局域网访问时设为 0.0.0.0
    --port 8080                     HTTP 监听端口
    --mqtt 127.0.0.1:1883           MQTT 服务器地址；用户名和密码由环境变量 GH_MQTT_USER、GH_MQTT_PASSWORD 提供
    --data data/greenhouse.db       数据库文件，不存在时自动创建；备份和固件保存在同一目录
    --web ../web/dist               网页端构建产物目录
    --keep 400                      分钟数据保留天数
    --reset 用户名                  重置指定账号的密码，输出新密码后退出；后端运行期间也可执行
    --test-robot 0                  仅供测试：允许推送到本机该端口的模拟群机器人";

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let mut set = [
        ("--address", "127.0.0.1"),
        ("--port", "8080"),
        ("--mqtt", "127.0.0.1:1883"),
        ("--data", "data/greenhouse.db"),
        ("--web", "../web/dist"),
        ("--keep", "400"),
        ("--test-robot", "0"),
        ("--reset", ""),
    ]
    .map(|(k, v)| (k, v.to_string()));
    let mut given = std::env::args().skip(1);
    while let Some(k) = given.next() {
        let (Some(s), Some(v)) = (set.iter_mut().find(|s| s.0 == k), given.next()) else {
            println!("{HELP}");
            return Ok(());
        };
        s.1 = v;
    }
    let [address, port, broker, data, web, keep, robot, forgot] = set.map(|s| s.1);
    let open = || Store::open(Path::new(&data)).map(Arc::new).map_err(|e| format!("无法打开数据库 {data}：{e}"));
    if !forgot.is_empty() {
        let password = Auth::new(open()?).reset(&forgot).map_err(|e| e.to_string())?;
        println!("账号 {forgot} 的新密码：{password}\n登录后请在“我的 → 修改密码”中更改");
        return Ok(());
    }
    let (host, mqtt_port) = broker.rsplit_once(':').ok_or("--mqtt 的格式为 地址:端口")?;
    let number = |k: &str, v: &str| v.parse::<u16>().map_err(|_| format!("{k} 须为 0～65535 的整数"));
    let (port, mqtt_port, keep, robot) = (number("--port", &port)?, number("--mqtt 的端口", mqtt_port)?, number("--keep", &keep)?, number("--test-robot", &robot)?);

    if keep == 0 {
        return Err("--keep 不能小于 1".into());
    }

    let listener = TcpListener::bind((address.as_str(), port)).await.map_err(|e| format!("无法监听 {address}:{port}：{e}"))?;
    let port = listener.local_addr()?.port();
    let store = open()?;
    let hub = Arc::new(Hub::new(store.clone(), Notify::new((robot > 0).then_some(robot)))?);
    let publish = mqtt::connect(host, mqtt_port, hub.clone());
    upkeep::start(store.clone(), hub.clone(), keep.into());
    let clock = hub.clone();
    std::thread::spawn(move || {
        loop {
            std::thread::sleep(Duration::from_secs(1));
            calm("检测控制器在线状态", || clock.tick(Instant::now()));
        }
    });

    let app = Arc::new(api::App { auth: Auth::new(store.clone()), store: store.clone(), hub: hub.clone(), publish, port, since: Instant::now() });
    log!("后端已启动：http://{address}:{port}");
    let serve = axum::serve(listener.tap_io(|s| drop(s.set_nodelay(true))), api::router(app, Path::new(&web))).with_graceful_shutdown(stop());
    tokio::select! {
        r = serve => r?,
        _ = async { stop().await; tokio::time::sleep(Duration::from_secs(5)).await } => {} // 停止时最多等待 5 s，不再等待仍未结束的请求
    }
    log!("正在停止，写入剩余数据");
    hub.notify.finish();
    store.close();
    log!("已停止");
    std::process::exit(0) // 直接退出进程：数据库已停止写入，其余线程会一直阻塞在写锁上
}

/// 等待停止信号：Ctrl+C、关闭控制台窗口或系统关机
async fn stop() {
    #[cfg(windows)]
    {
        use tokio::signal::windows::{ctrl_break, ctrl_c, ctrl_close, ctrl_shutdown};
        let (Ok(mut a), Ok(mut b), Ok(mut c), Ok(mut d)) = (ctrl_c(), ctrl_break(), ctrl_close(), ctrl_shutdown()) else { return std::future::pending().await };
        tokio::select! { _ = a.recv() => {}, _ = b.recv() => {}, _ = c.recv() => {}, _ = d.recv() => {} }
    }
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let (Ok(mut a), Ok(mut b)) = (signal(SignalKind::interrupt()), signal(SignalKind::terminate())) else { return std::future::pending().await };
        tokio::select! { _ = a.recv() => {}, _ = b.recv() => {} }
    }
}
