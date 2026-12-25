//! 公用的测试环境：运行完整的后端，从外部发起 HTTP 请求和 WebSocket 连接；MQTT 收发以模拟实现代替，消息直接交给 Hub
#![allow(dead_code, unused_imports)] // 性能测试只使用其中一部分
pub use axum::Router;
pub use axum::body::{Body, to_bytes};
pub use axum::http::{Request, Response};
pub use futures_util::{SinkExt, StreamExt};
pub use greenhouse_server::{Refuse, api::App, api::router, auth::Auth, hub::Hub, notify::Notify, store::Store};
pub use serde_json::{Value, json};
pub use std::path::{Path, PathBuf};
pub use std::sync::atomic::{AtomicBool, AtomicU32, Ordering::SeqCst};
pub use std::sync::{Arc, Mutex, Once};
pub use std::time::{Duration, Instant};
pub use tokio::time::timeout;
pub use tokio_tungstenite::tungstenite::Message;
pub use tower::ServiceExt;

/// 测试数据的起始时间：2026-12-24 00:00
pub const T: u32 = 20_811 * 1440;

/// 每项测试使用独立的目录
pub struct Rig {
    pub folder: PathBuf,
    pub app: Arc<App>,
    pub web: Router,
    pub sent: Arc<Mutex<Vec<(String, Value)>>>, // 已发布的 MQTT 消息
    pub broken: Arc<AtomicBool>,                // 置位后模拟发布失败
    pub token: String,                          // 当前用户的令牌，默认为管理员
}

impl Rig {
    /// 初始状态：已有一名管理员，1 号大棚的控制器、巡检小车和仿真程序均在线，尚无数据
    pub async fn new() -> Rig {
        Rig::with(None).await
    }

    pub async fn with(robot: Option<u16>) -> Rig {
        static N: AtomicU32 = AtomicU32::new(0);
        static CLEAN: Once = Once::new();
        let temp = std::env::temp_dir();
        // 清理以往测试遗留的目录，仍被占用而无法删除的予以忽略
        CLEAN.call_once(|| {
            for f in std::fs::read_dir(&temp).unwrap().flatten().filter(|f| f.file_name().to_string_lossy().starts_with("greenhouse-test-")) {
                let _ = std::fs::remove_dir_all(f.path());
            }
        });
        let folder = temp.join(format!("greenhouse-test-{}-{}", std::process::id(), N.fetch_add(1, SeqCst)));
        let mut r = Rig::open(folder, robot);
        for who in ["esp32", "car", "sim"] {
            r.hear(&format!("online/{who}"), "1");
        }
        r.token = r.post("/api/setup", json!({"name": "管理员", "password": "12345678"})).await.1["token"].as_str().unwrap().into();
        r
    }

    pub fn open(folder: PathBuf, robot: Option<u16>) -> Rig {
        let (sent, broken) = (Arc::new(Mutex::new(vec![])), Arc::new(AtomicBool::new(false)));
        let store = Arc::new(Store::open(&folder.join("greenhouse.db")).unwrap());
        let hub = Arc::new(Hub::new(store.clone(), Notify::new(robot)).unwrap());
        hub.link(true);
        let (s, b) = (sent.clone(), broken.clone());
        let publish = Box::new(move |topic: &str, text: &str| {
            if b.load(SeqCst) {
                return Err(Refuse(503, "MQTT 服务器未连接，请稍后重试".into()));
            }
            s.lock().unwrap().push((topic.to_string(), serde_json::from_str(text).unwrap()));
            Ok(())
        });
        let app = Arc::new(App { auth: Auth::new(store.clone()), store, hub, publish, port: 8080, since: Instant::now() });
        let web = router(app.clone(), Path::new("不存在的目录"));
        Rig { folder, app, web, sent, broken, token: String::new() }
    }

    /// 模拟后端重启：以同一数据库重新创建后端，此时控制器尚未重新上线
    pub fn again(&self) -> Rig {
        let mut r = Rig::open(self.folder.clone(), None);
        r.token = self.token.clone();
        r
    }

    /// 模拟 1 号大棚上报一条消息
    pub fn hear(&self, topic: &str, text: impl ToString) {
        self.from("1", topic, text);
    }

    pub fn from(&self, house: &str, topic: &str, text: impl ToString) -> bool {
        self.app.hub.receive(house, topic, text.to_string().as_bytes(), false)
    }

    /// 模拟 1 号大棚从第 a 分钟到第 b 分钟逐分钟上报 state，上报前由 change 修改内容
    pub fn run(&self, a: u32, b: u32, change: impl Fn(&mut Value)) {
        for t in a..=b {
            let mut m = state(T + t);
            change(&mut m);
            self.hear("state", m);
        }
    }

    /// 直接对数据库执行 SQL
    pub fn sql(&self, text: &str) {
        rusqlite::Connection::open(self.folder.join("greenhouse.db")).unwrap().execute(text, []).unwrap();
    }

    pub fn sent(&self) -> Vec<(String, Value)> {
        std::mem::take(&mut self.sent.lock().unwrap())
    }

    pub async fn ask(&self, method: &str, path: &str, body: impl Into<Body>) -> Response<Body> {
        let q = Request::builder().method(method).uri(path).header("Authorization", format!("Bearer {}", self.token)).body(body.into()).unwrap();
        self.web.clone().oneshot(q).await.unwrap()
    }

    pub async fn call(&self, method: &str, path: &str, body: impl Into<Body>) -> (u16, Value) {
        let r = self.ask(method, path, body).await;
        let status = r.status().as_u16();
        (status, serde_json::from_slice(&to_bytes(r.into_body(), usize::MAX).await.unwrap()).unwrap_or_default())
    }

    /// GET 请求，要求返回 200
    pub async fn get(&self, path: &str) -> Value {
        let (code, v) = self.call("GET", path, "").await;
        assert_eq!(code, 200, "{path} {v}");
        v
    }

    pub async fn post(&self, path: &str, body: Value) -> (u16, Value) {
        self.call("POST", path, body.to_string()).await
    }

    pub async fn delete(&self, path: &str) -> (u16, Value) {
        self.call("DELETE", path, "").await
    }

    /// 添加成员，返回以该成员身份登录后的环境
    pub async fn join(&self, name: &str, role: &str) -> Rig {
        assert_eq!(self.post("/api/members", json!({"name": name, "password": "12345678", "role": role})).await.0, 204);
        self.enter(name, "12345678").await
    }

    pub async fn enter(&self, name: &str, password: &str) -> Rig {
        let (code, me) = self.post("/api/login", json!({"name": name, "password": password})).await;
        assert_eq!(code, 200, "{me}");
        Rig {
            folder: self.folder.clone(),
            app: self.app.clone(),
            web: self.web.clone(),
            sent: self.sent.clone(),
            broken: self.broken.clone(),
            token: me["token"].as_str().unwrap().into(),
        }
    }

    pub async fn alarms(&self) -> Vec<Value> {
        self.get("/api/alarms").await.as_array().unwrap().clone()
    }
}

/// 各项数值均正常的一条 state
pub fn state(t: u32) -> Value {
    let zone = json!({"T": 16.12, "RH": 83.7, "CO2": 812, "soil": 75.2, "RHfix": 84.9, "CO2fix": 790, "sd": 0.6, "light": 8.2, "doubt": 0, "lost": 0, "guard": 0,
        "u": [0.42, 0.1, 0, 0.2, 0, 0, 1, 0], "manual": 2, "left": [0, 30, 0, 0, 0, 0, 0, 0]});
    json!({"t": t, "set": {"T": 16.1, "RH": 84}, "plan": [[0, 16.1, 84]], "out": {"T": -3.2, "RH": 78, "G": 120}, "zones": [zone, zone, zone, zone]})
}

pub fn truth(t: u32) -> Value {
    let zone = json!({"T": 16.08, "RH": 85, "CO2": 780, "soil": 75});
    json!({"t": t, "zones": [zone, zone, zone, zone]})
}

pub fn len(v: &Value) -> usize {
    v.as_array().unwrap().len()
}

// ---- WebSocket ----
pub type Line = tokio_tungstenite::WebSocketStream<tokio_tungstenite::MaybeTlsStream<tokio::net::TcpStream>>;

/// 监听本机的随机端口，返回 WebSocket 地址
pub async fn listen(r: &Rig) -> String {
    let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("ws://{}/ws/state", l.local_addr().unwrap());
    let web = r.web.clone();
    tokio::spawn(async move { axum::serve(l, web).await });
    url
}

pub async fn connect(url: &str, first: Value) -> Line {
    let mut s = tokio_tungstenite::connect_async(url).await.unwrap().0;
    s.send(Message::text(first.to_string())).await.unwrap();
    s
}

/// 建立已通过令牌校验的连接，选择大棚 house
pub async fn page(url: &str, r: &Rig, house: &str) -> Line {
    let mut s = connect(url, json!({"token": r.token, "house": house})).await;
    assert_eq!(next(&mut s).await, json!({"topic": "hello"}));
    s
}

/// 下一条消息，忽略心跳；连接关闭时返回状态码
pub async fn next(s: &mut Line) -> Value {
    loop {
        match timeout(Duration::from_secs(8), s.next()).await.expect("等待消息超时") {
            Some(Ok(Message::Text(t))) if t.contains(r#""topic":"beat""#) => {}
            Some(Ok(Message::Text(t))) => return serde_json::from_str(&t).unwrap(),
            Some(Ok(Message::Close(Some(c)))) => return json!(u16::from(c.code)),
            other => panic!("{other:?}"),
        }
    }
}

/// 下一条指定主题消息的 data
pub async fn next_of(s: &mut Line, topic: &str) -> Value {
    loop {
        let m = next(s).await;
        assert!(m.is_object(), "连接已关闭：{m}");
        if m["topic"] == topic {
            return m["data"].clone();
        }
    }
}
