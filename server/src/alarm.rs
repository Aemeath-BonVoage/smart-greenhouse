//! 报警判定：触发与恢复条件。判定依据为控制器每分钟上报的 state；通信中断的分区读数已过期，不参与判定
use crate::message::{State, Zone};
use crate::settings::Settings;
use crate::store::Store;
use crate::{Reply, date, log, no, notify};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

/// 判定恢复所需的稳定时长，min。数据中断超过该时长时状态未知，持续时间重新计算
const STEADY: u32 = 5;
/// 湿度偏差估计的标准差低于该值时视为可靠，%RH
const SURE: f64 = 2.0;

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Debug, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Cold,
    Hot,
    Wet,
    Co2,
    Dry,
    Bias,
    Lost,
    Guard,
    Offline,
}
use Kind::*;

/// 报警规则。lost、guard、offline 无阈值，lost、guard 无持续时间
#[derive(Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rule {
    pub on: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub limit: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub minutes: Option<u32>,
}
pub type Rules = BTreeMap<Kind, Rule>;

impl Kind {
    pub const ALL: [Kind; 9] = [Cold, Hot, Wet, Co2, Dry, Bias, Lost, Guard, Offline];

    /// 报警级别：2 紧急，1 一般，0 提示
    pub fn level(self) -> u8 {
        match self {
            Cold | Hot | Lost | Guard | Offline => 2,
            Wet | Co2 | Dry => 1,
            Bias => 0,
        }
    }

    /// 阈值的下限、上限与恢复回差；无阈值的类型返回 None
    fn range(self) -> Option<(f64, f64, f64)> {
        match self {
            Cold => Some((-10.0, 25.0, 0.5)),
            Hot => Some((15.0, 60.0, 0.5)),
            Wet => Some((40.0, 100.0, 1.0)),
            Co2 => Some((500.0, 10_000.0, 50.0)),
            Dry => Some((0.0, 98.0, 2.0)),
            Bias => Some((1.5, 20.0, 1.0)),
            Lost | Guard | Offline => None,
        }
    }

    /// 名称与单位
    fn words(self) -> (&'static str, &'static str) {
        match self {
            Cold | Hot => ("温度", " ℃"),
            Wet => ("湿度", "%"),
            Co2 => (" CO₂ ", " ppm"),
            Dry => ("土壤水分", "%"),
            Bias => ("湿度传感器偏差", " %RH"),
            Lost => ("传感器通信中断", ""),
            Guard => ("安全保护", ""),
            Offline => ("控制器离线", ""),
        }
    }

    pub fn check(self, rule: Option<&Rule>) -> Reply<()> {
        let name = self.words().0.trim();
        let Some(rule) = rule else { return no(400, format!("缺少“{name}”的报警设置")) };
        match (self.range(), rule.limit) {
            (Some((a, b, _)), x) if !x.is_some_and(|x| (a..=b).contains(&x)) => return no(400, format!("{name}报警阈值须在 {a}～{b}{} 之间", self.words().1)),
            (None, Some(_)) => return no(400, format!("{name}报警不支持设置阈值")),
            _ => {}
        }
        let least = (self == Offline) as u32;
        match (self, rule.minutes) {
            (Lost | Guard, None) => Ok(()),
            (Lost | Guard, Some(_)) => no(400, format!("{name}报警不支持设置持续时间")),
            (_, Some(m)) if (least..=1440).contains(&m) => Ok(()),
            _ => no(400, format!("{name}报警的持续时间须在 {least}～1440 分钟之间")),
        }
    }

    /// 用于判定的当前值，lost 与 guard 取 0 或 1；数据无效或估计不可靠时为 None
    fn value(self, z: &Zone) -> Option<f64> {
        let fresh = |x: f64| (z.lost == 0).then_some((x * 100.0).round() / 100.0);
        match self {
            Cold | Hot => fresh(z.t),
            Wet => fresh(z.rh_fix),
            Co2 => fresh(z.co2_fix),
            Dry => fresh(z.soil),
            Bias => fresh((z.rh - z.rh_fix).abs()).filter(|_| z.sd < SURE),
            Lost => Some(z.lost as f64),
            Guard => Some(z.guard as f64),
            Offline => None,
        }
    }

    /// 越过阈值的幅度，未越过时为负
    fn over(self, limit: Option<f64>, v: f64) -> f64 {
        let over = v - limit.unwrap_or(0.5);
        if matches!(self, Cold | Dry) { -over } else { over }
    }
}

/// 一条报警记录，序列化结果即客户端接口格式
#[derive(Clone, Debug, Serialize)]
pub struct Alarm {
    pub id: i64,
    pub house: String,
    pub kind: Kind,
    pub zone: u8,
    pub level: u8,
    pub t: u32,
    pub end: Option<u32>,
    pub worst: Option<f64>,
    pub limit: Option<f64>,
    pub seen: Option<String>,
}

/// 新触发、新恢复或极值更新的报警及当时的数值；安全保护的数值为温度
pub struct News {
    pub alarm: Alarm,
    value: f64,
    pub worse: bool, // 仅极值更新，不发送至群机器人
}

/// 单个分区单类报警的判定状态
#[derive(Default)]
struct Track {
    open: Option<i64>,  // 未恢复报警的编号
    worst: f64,         // 最严重时的数值
    since: Option<u32>, // 未报警时为开始越限的时间，报警期间为开始恢复正常的时间
    last: u32,          // 上次判定的时间
}

/// 单座大棚的报警状态。未恢复的报警保存在数据库中，后端重启后继续判定
#[derive(Default)]
pub struct Watch(BTreeMap<(Kind, u8), Track>);

impl Watch {
    pub fn new(open: Vec<Alarm>) -> Watch {
        Watch(open.into_iter().map(|a| ((a.kind, a.zone), Track { open: Some(a.id), worst: a.worst.unwrap_or_default(), ..Track::default() })).collect())
    }

    /// 处理一分钟的数据，返回新触发、新恢复和极值更新的报警
    pub fn minute(&mut self, store: &Store, house: &str, m: &State, rules: &Rules, online: bool) -> Vec<News> {
        let mut news = vec![];
        for (&kind, rule) in rules.iter().filter(|(_, r)| r.on) {
            for (zone, z) in (1..).zip(&m.zones) {
                let one = kind.value(z).and_then(|v| self.step(store, house, (kind, zone), rule, m.t, v));
                news.extend(one.map(|n| if kind == Guard { News { value: z.t, ..n } } else { n }));
            }
        }
        // 控制器重新上线后，须连续上报满稳定时长，离线报警才判定为恢复
        if online {
            news.extend(self.step(store, house, (Offline, 0), &rules[&Offline], m.t, 0.0));
        }
        news
    }

    fn step(&mut self, store: &Store, house: &str, at: (Kind, u8), rule: &Rule, t: u32, v: f64) -> Option<News> {
        let k = self.0.entry(at).or_default();
        if t.abs_diff(k.last) > STEADY {
            k.since = None;
        } else if t <= k.last {
            return None; // 重复或迟到的数据
        }
        k.last = t;
        let over = at.0.over(rule.limit, v);
        let done = if let Some(id) = k.open {
            let worse = rule.limit.is_some() && over > at.0.over(rule.limit, k.worst);
            if over > -at.0.range().map_or(0.0, |r| r.2) {
                k.since = None;
                if !worse {
                    return None;
                }
                k.worst = v;
                return store.worse(id, v).inspect_err(|e| log!("报警写入失败：{e}")).ok().map(|alarm| News { alarm, value: v, worse });
            }
            if t - *k.since.get_or_insert(t) < STEADY {
                return None;
            }
            (k.open, k.since) = (None, None);
            store.end_alarm(id, t)
        } else {
            if over <= 0.0 {
                k.since = None;
                return None;
            }
            if k.since.is_none() || over > at.0.over(rule.limit, k.worst) {
                k.worst = v;
            }
            if t - *k.since.get_or_insert(t) < rule.minutes.unwrap_or(0) {
                return None;
            }
            k.since = None;
            store.add_alarm(house, at, t, rule.limit.map(|_| k.worst), rule.limit).inspect(|a| k.open = Some(a.id))
        };
        done.inspect_err(|e| log!("报警写入失败：{e}")).ok().map(|alarm| News { alarm, value: v, worse: false })
    }

    /// 控制器离线达到设定时长时生成报警。t 为最后一次收到 state 的时间
    pub fn offline(&mut self, store: &Store, house: &str, t: u32) -> Option<News> {
        let k = self.0.entry((Offline, 0)).or_default();
        if k.open.is_some() {
            return None;
        }
        let alarm = store.add_alarm(house, (Offline, 0), t, None, None).inspect_err(|e| log!("报警写入失败：{e}")).ok()?;
        k.open = Some(alarm.id);
        Some(News { alarm, value: 0.0, worse: false })
    }

    /// 控制器再次离线，已累计的稳定时长清零
    pub fn away(&mut self) {
        self.0.entry((Offline, 0)).or_default().since = None;
    }

    /// 应用新的报警设置：已关闭或按新阈值不再越限的报警立即结束，仍越限的更新为新阈值
    pub fn retune(&mut self, store: &Store, old: &Rules, new: &Rules, now: Option<&State>) -> Vec<Alarm> {
        let mut changed = vec![];
        for (&(kind, zone), k) in &mut self.0 {
            let rule = &new[&kind];
            if rule.on == old[&kind].on && rule.limit == old[&kind].limit {
                continue;
            }
            k.since = None;
            let Some(id) = k.open else { continue };
            let value = now.and_then(|m| kind.value(m.zones.get((zone as usize).wrapping_sub(1))?));
            let done = if !rule.on || value.is_some_and(|v| kind.over(rule.limit, v) <= 0.0) {
                k.open = None;
                store.end_alarm(id, now.map_or(0, |m| m.t))
            } else {
                store.new_bound(id, rule.limit)
            };
            changed.extend(done.inspect_err(|e| log!("报警写入失败：{e}")));
        }
        changed
    }
}

/// 群机器人推送的正文，面向种植人员
pub fn say(n: &News, s: &Settings) -> String {
    let a = &n.alarm;
    let zone = s.zones.get((a.zone as usize).wrapping_sub(1)).map_or("", |z| &z.name);
    let ((what, unit), v, minutes) = (a.kind.words(), short(n.value), s.alarms[&a.kind].minutes.unwrap_or(0));
    let text = match (a.kind, a.end) {
        (Lost, None) => format!("{zone}传感器通信中断，设备保持当前开度，请检查接线与供电"),
        (Lost, _) => format!("{zone}传感器通信已恢复"),
        (Guard, None) if n.value > 20.0 => format!("{zone}温度 {v} ℃，超过安全上限，控制器已强制开启风机和侧窗，关闭加热和补光"),
        (Guard, None) => format!("{zone}温度 {v} ℃，低于安全下限，控制器已强制开启加热，关闭风机和侧窗"),
        (Guard, _) => format!("{zone}温度恢复至 {v} ℃，安全保护已解除"),
        (Offline, None) => format!("控制器已离线{}，请检查大棚的供电与网络。断网期间控制器按原设定继续运行", long(minutes)),
        (Offline, _) => "控制器已恢复连接".into(),
        (_, None) => {
            let beyond = if matches!(a.kind, Cold | Dry) { "低于" } else { "高于" };
            let (what, limit) = (what.trim_end(), short(a.limit.unwrap_or_default()));
            if minutes == 0 {
                format!("{zone}{what} {v}{unit}，{beyond}阈值 {limit}{unit}")
            } else {
                format!("{zone}{what} {v}{unit}，{beyond}阈值 {limit}{unit} 已持续{}", long(minutes))
            }
        }
        (_, Some(_)) => format!("{zone}{what}已恢复正常，当前 {v}{unit}"),
    };
    notify::titled(&s.name, &format!("{text}（{}）", date(a.end.unwrap_or(a.t)).format("%-m月%-d日 %H:%M")))
}

/// 最多保留一位小数，整数不带小数点
fn short(x: f64) -> String {
    ((x * 10.0).round() / 10.0).to_string()
}

/// 时长的文字形式，前置空格用于分隔中文与数字
fn long(minutes: u32) -> String {
    match (minutes / 60, minutes % 60) {
        (0, m) => format!(" {m} 分钟"),
        (h, 0) => format!(" {h} 小时"),
        (h, m) => format!(" {h} 小时 {m} 分钟"),
    }
}
