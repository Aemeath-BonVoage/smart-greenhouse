//! 大棚资料与报警设置，格式见 docs/protocol.md
use crate::alarm::{Kind, Rules};
use crate::log;
use crate::notify::{Robot, To};
use crate::{Refuse, Reply, no};
use chrono::NaiveDate;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

#[derive(Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Settings {
    pub name: String,
    area: f64,
    pub zones: [Zone; 4],
    rated: Rated,
    pub alarms: Rules,
    pub notify: Robot,
}

#[derive(Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Zone {
    pub name: String,
    crop: String,
    since: String, // 种植日期，未填写时为空
}

/// 每平方米的额定值：加热、补光为 W，CO₂ 补给为 g/h，滴灌、喷雾为 L/h
#[derive(Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Rated {
    heat: f64,
    lamp: f64,
    co2: f64,
    drip: f64,
    mist: f64,
}

/// 新接入大棚的默认设置
fn default(id: &str) -> Value {
    let name = if id.bytes().all(|b| b.is_ascii_digit()) { format!("{id} 号大棚") } else { format!("大棚 {id}") };
    let zones: Vec<_> = (1..=4).map(|z| json!({"name": format!("{z} 区"), "crop": "", "since": ""})).collect();
    json!({
        "name": name, "area": 384, "zones": zones,
        "rated": {"heat": 220, "lamp": 60, "co2": 10.8, "drip": 3, "mist": 0.25},
        "alarms": {
            "cold": {"on": true, "limit": 10, "minutes": 10}, "hot": {"on": true, "limit": 33, "minutes": 10},
            "wet": {"on": true, "limit": 90, "minutes": 30}, "co2": {"on": true, "limit": 1500, "minutes": 10},
            "dry": {"on": true, "limit": 60, "minutes": 30}, "bias": {"on": true, "limit": 5, "minutes": 0},
            "lost": {"on": true}, "guard": {"on": true}, "offline": {"on": true, "minutes": 1},
        },
        "notify": {"to": "none", "url": ""},
    })
}

/// 将 b 中的字段逐层合并至 a
fn merge(a: &mut Value, b: Value) {
    match (a, b) {
        (Value::Object(a), Value::Object(b)) => b.into_iter().for_each(|(k, v)| merge(a.entry(k).or_insert(Value::Null), v)),
        (Value::Array(a), Value::Array(b)) if a.len() == b.len() => a.iter_mut().zip(b).for_each(|(a, b)| merge(a, b)),
        (a, b) => *a = b,
    }
}

impl Settings {
    /// 解析数据库中的设置。旧记录缺少的新增字段采用默认值
    pub fn load(id: &str, text: &str) -> Settings {
        let with = |patch| {
            let mut all = default(id);
            merge(&mut all, patch);
            serde_json::from_value(all)
        };
        serde_json::from_str(text).and_then(with).unwrap_or_else(|_| {
            log!("大棚 {id} 的设置解析失败，使用默认设置"); // 设置包含群机器人地址，日志不输出具体内容
            with(json!({})).expect("默认设置有效")
        })
    }

    /// 合并部分修改并返回新的设置。含未知字段、类型错误或超出范围时拒绝
    pub fn with(&self, patch: Value) -> Reply<Settings> {
        let mut all = json!(self);
        merge(&mut all, patch);
        let mut new: Settings = serde_json::from_value(all).map_err(|e| Refuse(400, format!("设置内容无效：{e}").into()))?;
        new.check()?;
        Ok(new)
    }

    /// 湿度报警阈值，用于历史曲线和日报统计超限分钟数
    pub fn wet(&self) -> Option<f64> {
        self.alarms[&Kind::Wet].limit
    }

    /// 对所有用户可见的设置，不含群机器人配置
    pub fn open(&self) -> Value {
        let mut all = json!(self);
        all.as_object_mut().map(|m| m.remove("notify"));
        all
    }

    fn check(&mut self) -> Reply<()> {
        tidy(&mut self.name, 1, "大棚名称")?;
        for z in &mut self.zones {
            tidy(&mut z.name, 1, "分区名称")?;
            tidy(&mut z.crop, 0, "作物")?;
            if !z.since.is_empty() && NaiveDate::parse_from_str(&z.since, "%Y-%m-%d").is_err() {
                return no(400, "种植日期格式须为 YYYY-MM-DD");
            }
        }
        if !(1.0..=1e6).contains(&self.area) {
            return no(400, "面积须在 1～1000000 m² 之间");
        }
        let r = &self.rated;
        if [r.heat, r.lamp, r.co2, r.drip, r.mist].iter().any(|x| !(0.0..=10_000.0).contains(x)) {
            return no(400, "额定值须在 0～10000 之间");
        }
        for kind in Kind::ALL {
            kind.check(self.alarms.get(&kind))?;
        }
        if self.alarms[&Kind::Cold].limit >= self.alarms[&Kind::Hot].limit {
            return no(400, "低温报警阈值须低于高温报警阈值");
        }
        if self.notify.to == To::None {
            self.notify.url.clear();
        }
        Ok(())
    }
}

/// 规范化并校验名称：去除首尾空格，最多 20 个字符，不允许控制字符
fn tidy(s: &mut String, least: usize, what: &str) -> Reply<()> {
    *s = s.trim().into();
    if !(least..=20).contains(&s.chars().count()) || s.contains(char::is_control) {
        return no(400, format!("{what}长度须为 {least}～20 个字符"));
    }
    Ok(())
}
