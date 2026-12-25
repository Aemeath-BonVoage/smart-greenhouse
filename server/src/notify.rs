//! 群机器人推送：企业微信、钉钉、飞书。由独立线程发送，对方响应缓慢或故障时不影响数据接收。
//! 持有机器人地址即可向群内发送消息，因此地址不写入日志
use crate::{calm, log};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, SyncSender, channel, sync_channel};
use std::thread;
use std::time::{Duration, Instant};
use ureq::{Agent, Error};

const GATHER: Duration = Duration::from_secs(4); // 合并发送的时间窗口：群机器人每分钟最多接收 20 条
const AGAIN: [u64; 2] = [5, 20]; // 发送失败后的重试间隔，s
const LONG: usize = 1800; // 单条消息的长度上限，字节；企业微信限制为 2048 字节
/// 钉钉和飞书机器人按关键词校验消息内容。关键词固定，修改大棚名称后不影响推送
pub const KEYWORD: &str = "智慧大棚";

/// 消息内容附加关键词与大棚名称
pub fn titled(house: &str, text: &str) -> String {
    format!("【{KEYWORD}】{house}：{text}")
}

#[derive(Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum To {
    None,
    Wecom,
    Dingtalk,
    Feishu,
}

impl To {
    fn name(self) -> &'static str {
        match self {
            To::None => "群机器人",
            To::Wecom => "企业微信",
            To::Dingtalk => "钉钉",
            To::Feishu => "飞书",
        }
    }

    fn home(self) -> &'static str {
        match self {
            To::None => "https://",
            To::Wecom => "https://qyapi.weixin.qq.com/",
            To::Dingtalk => "https://oapi.dingtalk.com/",
            To::Feishu => "https://open.feishu.cn/",
        }
    }
}

#[derive(Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Robot {
    pub to: To,
    pub url: String,
}

enum Job {
    Say(Robot, String),
    Stop(Sender<()>),
}

pub struct Notify {
    jobs: SyncSender<Job>,
    agent: Agent,
    local: Option<String>,
}

impl Notify {
    /// port 仅供测试：允许推送到本机该端口的模拟群机器人
    pub fn new(port: Option<u16>) -> Notify {
        let agent = Agent::config_builder().timeout_global(Some(Duration::from_secs(10))).max_redirects(0).http_status_as_error(false).build().new_agent();
        let (jobs, inbox) = sync_channel(1000);
        let a = agent.clone();
        thread::spawn(move || work(inbox, &a));
        Notify { jobs, agent, local: port.map(|p| format!("http://127.0.0.1:{p}/")) }
    }

    /// 仅允许三家平台的官方地址，防止借后端访问内网地址（SSRF）
    pub fn allows(&self, r: &Robot) -> bool {
        let known = |home: &str| r.url.starts_with(home) && r.url.len() > home.len();
        r.to != To::None && r.url.len() <= 500 && r.url.bytes().all(|b| b.is_ascii_graphic()) && (known(r.to.home()) || self.local.as_deref().is_some_and(known))
    }

    /// 写入发送队列后立即返回
    pub fn say(&self, r: &Robot, text: String) {
        if r.to != To::None && self.jobs.try_send(Job::Say(r.clone(), text)).is_err() {
            log!("推送队列已满，丢弃一条消息");
        }
    }

    /// 立即发送一条消息并等待结果
    pub fn test(&self, r: &Robot, text: &str) -> Result<(), String> {
        if r.to == To::None { Err("尚未配置群机器人".into()) } else { post(&self.agent, r, text) }
    }

    /// 退出前调用：立即发送待发消息，最多等待 5 s
    pub fn finish(&self) {
        let (done, wait) = channel();
        if self.jobs.try_send(Job::Stop(done)).is_ok() {
            let _ = wait.recv_timeout(Duration::from_secs(5));
        }
    }
}

/// 待合并发送至同一机器人的消息
struct Batch {
    robot: Robot,
    lines: Vec<String>,
    tried: usize,
    due: Instant,
}

fn work(inbox: Receiver<Job>, agent: &Agent) {
    let mut waiting: Vec<Batch> = vec![];
    loop {
        let next = waiting.iter().map(|b| b.due).min();
        let job = match next {
            Some(due) => inbox.recv_timeout(due.saturating_duration_since(Instant::now())),
            None => inbox.recv().map_err(|_| RecvTimeoutError::Disconnected),
        };
        match job {
            Ok(Job::Say(robot, line)) => match waiting.iter_mut().find(|b| b.tried == 0 && b.robot == robot) {
                Some(b) => b.lines.push(line),
                None => waiting.push(Batch { robot, lines: vec![line], tried: 0, due: Instant::now() + GATHER }),
            },
            Err(RecvTimeoutError::Timeout) => {
                let now = Instant::now();
                for b in waiting.extract_if(.., |b| b.due <= now).collect::<Vec<_>>() {
                    waiting.extend(calm("推送报警", || send(agent, b)).flatten());
                }
            }
            Ok(Job::Stop(done)) => {
                waiting.drain(..).for_each(|b| drop(calm("推送报警", || send(agent, b))));
                let _ = done.send(());
            }
            Err(RecvTimeoutError::Disconnected) => return,
        }
    }
}

/// 发送一批消息。失败时返回该批以待重试，达到重试次数上限后放弃
fn send(agent: &Agent, mut b: Batch) -> Option<Batch> {
    let mut text = String::new();
    for (i, line) in b.lines.iter().enumerate() {
        if text.len() + line.len() > LONG {
            text += &format!("另有 {} 条，请在 APP 中查看", b.lines.len() - i);
            break;
        }
        text += line;
        text.push('\n');
    }
    let why = post(agent, &b.robot, text.trim_end()).err()?;
    let Some(&s) = AGAIN.get(b.tried) else {
        log!("群机器人推送失败 {} 次，已放弃：{why}", b.tried + 1);
        return None;
    };
    (b.tried, b.due) = (b.tried + 1, Instant::now() + Duration::from_secs(s));
    Some(b)
}

/// 发送一条消息，失败时返回原因。三家平台出错时同样返回 HTTP 200，须检查响应内容中的错误码
fn post(agent: &Agent, r: &Robot, text: &str) -> Result<(), String> {
    let (body, code, why) = match r.to {
        To::Feishu => (json!({"msg_type": "text", "content": {"text": text}}), "code", "msg"),
        _ => (json!({"msgtype": "text", "text": {"content": text}}), "errcode", "errmsg"),
    };
    let name = r.to.name();
    let mut got = agent.post(&r.url).content_type("application/json").send(body.to_string()).map_err(|e| match e {
        Error::Timeout(_) => format!("{name}响应超时"),
        _ => format!("无法连接{name}，请检查服务器网络"),
    })?;
    let reply = got.body_mut().with_config().limit(10_000).read_to_string().unwrap_or_default();
    let reply: Value = serde_json::from_str(&reply).unwrap_or_default();
    match (r.to, reply[code].as_i64()) {
        (_, Some(0)) => Ok(()),
        (To::Wecom, Some(93000)) | (To::Dingtalk, Some(300_001 | 300_005)) | (To::Feishu, Some(19001)) => Err(format!("{name}机器人不存在或地址有误，请重新复制地址")),
        (To::Dingtalk, Some(310_000)) | (To::Feishu, Some(19021 | 19022 | 19024)) => Err(format!("{name}机器人安全校验未通过，请将“自定义关键词”设为“{KEYWORD}”")),
        (To::Wecom, Some(45009)) | (To::Dingtalk, Some(130_101)) | (To::Feishu, Some(11232)) => Err(format!("推送过于频繁，{name}已限流，请稍后重试")),
        (_, Some(n)) => Err(format!("{name}拒绝接收：{}（{n}）", reply[why].as_str().unwrap_or("未说明原因").chars().take(200).collect::<String>())),
        (_, None) => Err(format!("{name}返回异常（HTTP {}），请检查地址", got.status().as_u16())),
    }
}
