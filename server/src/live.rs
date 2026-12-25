//! WebSocket 实时推送。连接后须先提交令牌，通过后才推送数据；令牌不放在 URL 中，避免写入日志
use crate::auth::Auth;
use axum::extract::ws::{CloseFrame, Message, Utf8Bytes, WebSocket};
use serde::Deserialize;
use std::time::Duration;
use tokio::sync::broadcast::{Sender, channel};
use tokio::time::{Instant, interval_at, timeout};

const WAIT: Duration = Duration::from_secs(5); // 等待令牌和发送单条消息的超时时间
const BEAT: Duration = Duration::from_secs(15); // 心跳周期，同时检查令牌有效性。客户端长时间未收到任何消息时，判定连接已失效并重连
const WAITING: usize = 4096; // 单个连接的积压上限，条；超出时断开，由客户端重连

#[derive(Clone)]
enum News {
    Text { house: Utf8Bytes, everyone: bool, text: Utf8Bytes },
    Check, // 有账号退出、修改密码或被删除，各连接须重新校验令牌
}

pub struct Live(Sender<News>);

impl Default for Live {
    fn default() -> Live {
        Live(channel(WAITING).0)
    }
}

/// 客户端消息：首条包含令牌和棚号，后续可切换大棚
#[derive(Deserialize, Default)]
#[serde(default)]
struct Ask {
    token: String,
    house: Option<String>,
}

fn ask(m: &Message) -> Ask {
    let mut a: Ask = m.to_text().ok().and_then(|t| serde_json::from_str(t).ok()).unwrap_or_default();
    a.house = a.house.filter(|h| !h.is_empty()); // 空字符串视为未指定
    a
}

impl Live {
    /// 推送消息，data 为 JSON 文本。写入队列后立即返回，不受客户端网络速度影响。报警推送至所有连接，不区分当前大棚
    pub fn push(&self, topic: &str, house: &str, data: &str) {
        self.send(topic, house, data, topic == "alarm");
    }

    /// everyone 为 true 时推送至所有连接，否则仅推送给正在查看该大棚的客户端
    pub fn send(&self, topic: &str, house: &str, data: &str, everyone: bool) {
        let text = format!(r#"{{"topic":"{topic}","house":"{house}","data":{data}}}"#).into();
        let _ = self.0.send(News::Text { house: house.into(), everyone, text }); // 无客户端连接时返回错误，可忽略
    }

    pub fn check(&self) {
        let _ = self.0.send(News::Check);
    }

    /// 处理一个客户端连接，直至断开。每个连接为独立任务，客户端断网时的发送阻塞不影响其他连接，阻塞超过 5 s 即断开
    pub async fn welcome(&self, mut s: WebSocket, auth: &Auth, first: Option<String>) {
        let mut news = self.0.subscribe();
        let hello = match timeout(WAIT, s.recv()).await {
            Ok(Some(Ok(m))) => ask(&m),
            _ => Ask::default(),
        };
        match auth.who(&hello.token) {
            Ok(Some(_)) => {}
            Ok(None) => return refuse(s).await,
            Err(_) => return, // 服务器内部错误，断开后由客户端重连，无需重新登录
        }
        let mut house = hello.house.or(first);
        let mut beat = interval_at(Instant::now() + BEAT, BEAT);
        let mut next = Message::text(r#"{"topic":"hello"}"#);
        while let Ok(Ok(())) = timeout(WAIT, s.send(next)).await {
            next = loop {
                tokio::select! {
                    n = news.recv() => match n {
                        // 连接时尚未接入大棚的，选择首个接入的大棚
                        Ok(News::Text { house: of, everyone, text }) => if everyone || *house.get_or_insert_with(|| of.to_string()) == *of.as_str() {
                            break Message::Text(text);
                        },
                        Ok(News::Check) => if let Ok(None) = auth.who(&hello.token) { return refuse(s).await },
                        Err(_) => return, // 积压超出上限
                    },
                    m = s.recv() => match m {
                        Some(Ok(m)) => house = ask(&m).house.or(house),
                        _ => return, // 客户端已断开
                    },
                    _ = beat.tick() => match auth.who(&hello.token) {
                        Ok(None) => return refuse(s).await,
                        _ => break Message::text(r#"{"topic":"beat"}"#),
                    },
                }
            };
        }
    }
}

/// 以状态码 4401 关闭连接，表示需要重新登录
async fn refuse(mut s: WebSocket) {
    let _ = timeout(WAIT, s.send(Message::Close(Some(CloseFrame { code: 4401, reason: "login".into() })))).await;
}
