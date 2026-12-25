//! 消息处理：维护各大棚的最新状态，写入数据库，判定报警，推送至客户端
use crate::alarm::{Alarm, Kind, News, Watch, say};
use crate::live::Live;
use crate::message::{self, LAST, State};
use crate::notify::{Notify, To};
use crate::settings::Settings;
use crate::store::Store;
use crate::{Refuse, Reply, lock, log, minute_now, no};
use serde::Serialize;
use serde_json::{Map, Value, json};
use std::borrow::Cow;
use std::error::Error;
use std::mem::replace;
use std::sync::atomic::{AtomicBool, Ordering::SeqCst};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

const MOST: usize = 64; // 大棚数量上限，防止异常消息使数据无限增长
const BACK: u32 = 60; // 仿真时间回退达到该值时判定为重新启动，min
const SILENT: Duration = Duration::from_secs(180); // 控制器在线但持续无数据的时限
const GRUMBLES: u32 = 20; // 每分钟写入日志的异常消息条数上限

/// 控制器、巡检小车与仿真程序的在线状态
#[derive(Clone, Copy, Default, PartialEq, Serialize)]
pub struct Online {
    pub esp32: bool,
    pub car: bool,
    pub sim: bool,
}

struct House {
    id: String,
    settings: Settings,
    online: Online,
    away: Option<Instant>, // 控制器离线的起始时刻，在线时为 None
    heard: Instant,        // 控制器最近一次上线或上报状态的时刻
    silent: bool,          // 因持续无数据判定为离线
    state: Option<String>, // 最近一条 state 的原文
    last: Option<u32>,     // 最近一条 state 的时间
    info: Option<String>,
    car: Option<String>,
    watch: Watch,
    old: bool, // 仿真正在回放历史数据：报警照常记录，但不推送至群机器人，也不判定控制器离线
}

pub struct Hub {
    store: Arc<Store>,
    pub live: Live,
    pub notify: Notify,
    linked: AtomicBool, // 是否已连接 MQTT 服务器
    houses: Mutex<Vec<House>>,
    bad: Mutex<(Instant, u32)>, // 当前计数周期的起始时刻与异常消息条数
}

impl Hub {
    pub fn new(store: Arc<Store>, notify: Notify) -> Result<Hub, Box<dyn Error>> {
        let mut houses = vec![];
        for h in store.houses()? {
            houses.push(House {
                settings: Settings::load(&h.id, &h.settings),
                online: Online::default(),
                away: Some(Instant::now()),
                heard: Instant::now(),
                silent: false,
                last: h.state.as_deref().and_then(|s| Some(message::state(s).ok()?.t)),
                state: h.state,
                info: h.info,
                car: None,
                watch: Watch::new(store.open_alarms(&h.id)?),
                old: false,
                id: h.id,
            });
        }
        Ok(Hub { store, live: Live::default(), notify, linked: AtomicBool::new(false), houses: Mutex::new(houses), bad: Mutex::new((Instant::now(), 0)) })
    }

    fn houses(&self) -> MutexGuard<'_, Vec<House>> {
        lock(&self.houses)
    }

    // ---- MQTT 消息 ----
    /// 处理一条消息，接入新大棚时返回 true。topic 不含前缀 greenhouse/棚号/，again 为 MQTT 的重发标志。
    /// 异常消息仅写入日志，不影响后续消息的处理
    pub fn receive(&self, id: &str, topic: &str, raw: &[u8], again: bool) -> bool {
        self.handle(id, topic, raw, again).unwrap_or_else(|e| {
            let text = String::from_utf8_lossy(&raw[..raw.len().min(800)]);
            self.grumble(format!("无法处理主题 {:?} 的消息：{e}，内容 {text:?}", format!("{id}/{topic}")));
            false
        })
    }

    /// 记录异常消息。主题与内容来自外部，须截断并限制条数，防止日志占满磁盘
    fn grumble(&self, what: String) {
        let mut bad = lock(&self.bad);
        if bad.0.elapsed() > Duration::from_secs(60) {
            if bad.1 > GRUMBLES {
                log!("另有 {} 条无法处理的消息，日志已省略", bad.1 - GRUMBLES);
            }
            *bad = (Instant::now(), 0);
        }
        bad.1 += 1;
        if bad.1 <= GRUMBLES {
            log!("{}", what.chars().take(300).collect::<String>());
        }
    }

    fn handle(&self, id: &str, topic: &str, raw: &[u8], again: bool) -> Result<bool, Box<dyn Error>> {
        if !(1..=16).contains(&id.len()) || !id.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-') {
            return Err("棚号须为 1～16 个小写字母、数字或连字符".into());
        }
        if matches!(topic, "command" | "sim" | "car/goal" | "car/result") {
            return Ok(false); // 发往其他设备的消息，包括后端自身发布的指令
        }
        let most = if matches!(topic, "state" | "past" | "truth") { 8000 } else { 500 };
        if raw.len() > most {
            return Err("内容过长".into());
        }
        let text = std::str::from_utf8(raw)?;
        let state = if matches!(topic, "state" | "past") { Some(message::state(text)?) } else { None };
        let mut houses = self.houses();
        let new = !houses.iter().any(|h| h.id == id);
        if new {
            if topic != "state" && (topic, text) != ("online/esp32", "1") {
                return Ok(false); // 未登记的大棚，待其控制器上线后再接入
            }
            self.welcome(&mut houses, id)?;
        }
        let sims = all_sims(&houses);
        let Some(h) = houses.iter_mut().find(|h| h.id == id) else { return Ok(false) };
        match (topic, state) {
            // 连接断开前已处理但未确认的消息会重发，不得判定为时间回退
            ("state", Some(m)) if !again || h.last.is_none_or(|last| m.t > last) => self.state(h, &m, text, sims)?,
            (_, Some(m)) => self.store.save_state(id, &m, None)?,
            ("truth", _) => {
                let m = message::truth(text)?;
                self.live.push("truth", id, text);
                self.store.save_truth(id, &m)?;
            }
            ("car/state", _) => {
                message::car(text)?;
                h.car = Some(text.into());
                self.live.push("car", id, text);
            }
            ("info", _) => {
                message::info(text)?;
                self.live.push("info", id, text);
                if h.info.as_deref() != Some(text) {
                    h.info = Some(text.into());
                    self.store.save_info(id, text)?;
                }
            }
            ("event", _) => self.event(id, text)?,
            ("online/esp32", _) => {
                (h.heard, h.silent) = (Instant::now(), false);
                self.online(h, Online { esp32: text == "1", ..h.online });
            }
            ("online/car", _) => self.online(h, Online { car: text == "1", ..h.online }),
            ("online/sim", _) => {
                let old = text == "2";
                if h.old && !old {
                    h.away = h.away.map(|_| Instant::now()); // 历史回放结束后，重新开始离线计时
                }
                h.old = old;
                self.online(h, Online { sim: old || text == "1", ..h.online });
            }
            _ => return Err("未知主题".into()),
        }
        Ok(new)
    }

    /// 登记新接入的大棚
    fn welcome(&self, houses: &mut Vec<House>, id: &str) -> Result<(), Box<dyn Error>> {
        if houses.len() >= MOST {
            return Err(format!("大棚数量已达上限 {MOST}").into());
        }
        let settings = Settings::load(id, "{}");
        self.store.add_house(id, &json!(settings).to_string())?;
        log!("接入新大棚：{id}");
        self.live.send("house", id, &json!({"id": id}).to_string(), true);
        let (online, heard) = (Online::default(), Instant::now());
        houses.push(House {
            id: id.into(),
            settings,
            online,
            away: Some(heard),
            heard,
            silent: false,
            state: None,
            last: None,
            info: None,
            car: None,
            watch: Watch::default(),
            old: false,
        });
        Ok(())
    }

    fn state(&self, h: &mut House, m: &State, text: &str, sims: bool) -> Result<(), Box<dyn Error>> {
        h.heard = Instant::now();
        if std::mem::take(&mut h.silent) {
            self.online(h, Online { esp32: true, ..h.online });
        }
        if h.online.sim && h.last.is_some_and(|last| m.t + BACK <= last) {
            log!("大棚 {} 的仿真已重新启动，清除上一次运行的数据", h.id);
            self.store.rewind(&h.id, m.t, sims)?;
            h.watch = Watch::new(self.store.open_alarms(&h.id)?);
        }
        let saved = self.store.save_state(&h.id, m, Some(text));
        (h.state, h.last) = (Some(text.into()), Some(m.t));
        self.live.push("state", &h.id, text);
        for n in h.watch.minute(&self.store, &h.id, m, &h.settings.alarms, h.online.esp32) {
            self.announce(h, &n);
        }
        Ok(saved?) // 写入失败（如磁盘已满）不影响推送与报警
    }

    fn event(&self, id: &str, text: &str) -> Result<(), Box<dyn Error>> {
        let mut m: Map<String, Value> = serde_json::from_str(text)?;
        let (Some(kind), Some(t)) = (m.get("type").and_then(Value::as_str), m.get("t").and_then(Value::as_u64).filter(|&t| t <= LAST as u64)) else {
            return Err("字段 t 或 type 无效".into());
        };
        if kind == "reply" {
            let (Some(n), Some(ok)) = (m.get("id").and_then(Value::as_i64), m.get("ok").and_then(Value::as_bool)) else { return Err("字段 id 或 ok 无效".into()) };
            if self.store.answer(id, n, ok, m.get("why").and_then(Value::as_str))? {
                self.tell(id, n)?;
            }
        } else if let Some(n) = self.store.add_event(id, t as u32, text)? {
            m.insert("n".into(), n.into());
            self.live.push("event", id, &Value::Object(m).to_string());
        }
        Ok(())
    }

    fn online(&self, h: &mut House, now: Online) {
        if now == h.online {
            return;
        }
        h.online = now;
        if now.esp32 {
            h.away = None;
        } else if h.away.is_none() {
            h.away = Some(Instant::now());
            h.watch.away();
        }
        self.live.push("online", &h.id, &json!(now).to_string());
    }

    /// 更新与 MQTT 服务器的连接状态。断开后无法获知设备状态，全部视为离线
    pub fn link(&self, up: bool) {
        self.linked.store(up, SeqCst);
        if !up {
            for h in self.houses().iter_mut() {
                h.old = false;
                self.online(h, Online::default());
            }
        }
    }

    pub fn linked(&self) -> bool {
        self.linked.load(SeqCst)
    }

    /// 每秒调用一次，判定控制器离线是否达到报警时长。按实际时间计时；now 由调用方传入，便于测试
    pub fn tick(&self, now: Instant) {
        for h in self.houses().iter_mut() {
            // 现场掉电后，MQTT 服务器可能恢复控制器掉电前的在线标记，因此以每分钟上报的状态为准。仿真可以暂停，不适用
            if h.online.esp32 && !h.online.sim && now.saturating_duration_since(h.heard) >= SILENT {
                h.silent = true;
                self.online(h, Online { esp32: false, ..h.online });
            }
            let rule = &h.settings.alarms[&Kind::Offline];
            let wait = Duration::from_secs(60 * rule.minutes.unwrap_or(1) as u64);
            if rule.on
                && !h.old
                && h.away.is_some_and(|a| now.saturating_duration_since(a) >= wait)
                && let Some(n) = h.watch.offline(&self.store, &h.id, h.last.unwrap_or_else(minute_now))
            {
                self.announce(h, &n);
            }
        }
    }

    /// 推送报警的触发、恢复与极值更新，其中极值更新仅推送给正在查看该大棚的客户端。提示级报警、极值更新和历史回放期间的报警不发送至群机器人；
    /// 极值更新附加 worse 标记，回放期间的附加 past 标记，客户端均不提醒
    fn announce(&self, h: &House, n: &News) {
        let mut data = json!(n.alarm);
        if h.old {
            data["past"] = true.into();
        }
        if n.worse {
            data["worse"] = true.into();
        }
        self.live.send("alarm", &h.id, &data.to_string(), !n.worse);
        if n.alarm.level > 0 && !n.worse && !h.old {
            self.notify.say(&h.settings.notify, say(n, &h.settings));
        }
    }

    fn show(&self, a: &Alarm) {
        self.live.push("alarm", &a.house, &json!(a).to_string());
    }

    // ---- 客户端接口 ----
    pub fn first(&self) -> Option<String> {
        self.houses().first().map(|h| h.id.clone())
    }

    pub fn has(&self, id: &str) -> bool {
        self.houses().iter().any(|h| h.id == id)
    }

    /// 各大棚的概况，JSON 文本
    pub fn list(&self) -> Reply<String> {
        let unseen = self.store.unseen()?;
        let one = |h: &House| {
            let (id, name, online, alarms) = (json!(h.id), json!(h.settings.name), json!(h.online), unseen.get(&h.id).unwrap_or(&0));
            format!(r#"{{"id":{id},"name":{name},"online":{online},"state":{},"alarms":{alarms}}}"#, or_null(&h.state))
        };
        Ok(format!("[{}]", self.houses().iter().map(one).collect::<Vec<_>>().join(",")))
    }

    /// 单座大棚的当前状态，JSON 文本
    pub fn latest(&self, id: &str) -> Reply<String> {
        let alarms = json!(self.store.live_alarms(id)?);
        let houses = self.houses();
        let h = houses.iter().find(|h| h.id == id);
        let part = |f: fn(&House) -> &Option<String>| h.map_or("null".into(), |h| or_null(f(h)));
        let online = json!(h.map_or(Online::default(), |h| h.online));
        Ok(format!(r#"{{"state":{},"car":{},"online":{online},"info":{},"alarms":{alarms}}}"#, part(|h| &h.state), part(|h| &h.car), part(|h| &h.info)))
    }

    pub fn online_now(&self, id: &str) -> Online {
        self.houses().iter().find(|h| h.id == id).map_or(Online::default(), |h| h.online)
    }

    pub fn settings(&self, id: &str) -> Reply<Settings> {
        self.houses().iter().find(|h| h.id == id).map(|h| h.settings.clone()).ok_or(NONE)
    }

    /// 各大棚的当前时间，用于清理历史数据。仿真时间快于实际时间，取仿真时间；非仿真大棚取服务器时钟，避免控制器时间有误而误删数据
    pub fn clocks(&self) -> Vec<(String, u32)> {
        let now = minute_now();
        self.houses().iter().map(|h| (h.id.clone(), h.last.filter(|_| h.online.sim).map_or(now, |t| t.max(now)))).collect()
    }

    /// 修改大棚资料与报警设置，返回修改后的设置
    pub fn change(&self, id: &str, mut patch: Value, who: &str) -> Reply<Settings> {
        let mut houses = self.houses();
        let h = houses.iter_mut().find(|h| h.id == id).ok_or(NONE)?;
        let new = h.settings.with(patch.clone())?;
        if new == h.settings {
            return Ok(new);
        }
        if new.notify.to != To::None && !self.notify.allows(&new.notify) {
            return no(400, "群机器人地址无效，须为所选平台提供的 https:// 地址");
        }
        self.store.save_settings(id, &json!(new).to_string())?;
        let old = replace(&mut h.settings, new.clone());
        let now = h.state.as_deref().and_then(|s| message::state(s).ok());
        for a in h.watch.retune(&self.store, &old.alarms, &new.alarms, now.as_ref()) {
            self.show(&a);
        }
        self.live.push("settings", id, &new.open().to_string());
        drop(houses);
        if let Some(robot) = patch.get_mut("notify").and_then(Value::as_object_mut) {
            robot.remove("url"); // 操作记录对所有用户可见，不得包含机器人地址
        }
        self.record(id, who, "settings", patch)?;
        Ok(new)
    }

    /// 删除大棚及其全部数据与记录。控制器在线时不允许删除，否则会立即重新接入
    pub fn remove(&self, id: &str, who: &str) -> Reply<()> {
        let check = |houses: &[House]| match houses.iter().find(|h| h.id == id) {
            None => no(404, "大棚不存在"),
            Some(h) if h.online.esp32 => no(409, "控制器在线时不能删除，请先断开控制器电源"),
            Some(h) => Ok(h.settings.name.clone()),
        };
        check(&self.houses())?;
        while self.store.trim(id, u32::MAX)? {
            std::thread::sleep(Duration::from_millis(2)); // 分钟数据量较大，每次删除一天，间隔期间其他大棚可继续写入
        }
        let mut houses = self.houses();
        let name = check(&houses)?;
        self.store.drop_house(id)?;
        houses.retain(|h| h.id != id);
        drop(houses);
        self.live.send("house", id, &json!({"id": id, "gone": true}).to_string(), true);
        self.record("", who, "house", json!({"do": "remove", "id": id, "name": name}))
    }

    /// 将报警标记为已处理；n 为 None 时标记全部
    pub fn see(&self, id: &str, n: Option<i64>, who: &str) -> Reply<()> {
        let marked = self.store.see_alarms(id, n, who)?;
        marked.iter().for_each(|a| self.show(a));
        match n {
            Some(n) if marked.is_empty() && !self.store.has_alarm(id, n)? => no(404, "报警不存在"),
            _ => Ok(()),
        }
    }

    // ---- 指令与操作记录 ----
    /// 记录一条指令并返回编号，由调用方发送
    pub fn issue(&self, id: &str, who: &str, content: &Value) -> Reply<i64> {
        let t = {
            let houses = self.houses();
            let Some(h) = houses.iter().find(|h| h.id == id && h.online.esp32) else { return no(503, "控制器离线，无法下发指令") };
            h.last
        };
        let n = self.store.add_command(id, t, who, content, None)?;
        self.tell(id, n)?;
        Ok(n)
    }

    /// 指令发送失败或响应超时，标记为失败
    pub fn give_up(&self, id: &str, n: i64, why: &str) -> Reply<()> {
        if self.store.give_up(n, why)? { self.tell(id, n) } else { Ok(()) }
    }

    /// 记录设置、成员、固件等变更。成员、固件和删除大棚的记录不属于具体大棚，id 为空，在所有大棚中可见；
    /// 全部大棚均连接仿真时，其时间取仿真时间，与其他记录保持同一顺序
    pub fn record(&self, id: &str, who: &str, kind: &str, mut what: Value) -> Reply<()> {
        what["type"] = kind.into();
        let houses = self.houses();
        let base = if id.is_empty() { houses.first().filter(|_| all_sims(&houses)) } else { houses.iter().find(|h| h.id == id) };
        let t = base.map_or_else(minute_now, clock);
        let see: Vec<_> = houses.iter().filter(|h| id.is_empty() || h.id == id).map(|h| h.id.clone()).collect();
        drop(houses);
        let n = self.store.add_command(id, Some(t), who, &what, Some(true))?;
        see.iter().try_for_each(|id| self.tell(id, n))
    }

    fn tell(&self, id: &str, n: i64) -> Reply<()> {
        if let Some(c) = self.store.command(n)? {
            self.live.push("command", id, &c.to_string());
        }
        Ok(())
    }
}

const NONE: Refuse = Refuse(404, Cow::Borrowed("尚未接入大棚"));

/// 全部大棚均连接仿真，未接入实际大棚
fn all_sims(houses: &[House]) -> bool {
    houses.iter().all(|h| h.online.sim)
}

/// 大棚的当前时间：连接仿真时为仿真时间，否则取服务器时钟。仿真断开后其时间可能超前，取较晚者，避免操作记录的次序颠倒
fn clock(h: &House) -> u32 {
    let now = minute_now();
    h.last.map_or(now, |t| if h.online.sim { t } else { t.max(now) })
}

fn or_null(x: &Option<String>) -> String {
    x.clone().unwrap_or("null".into())
}
