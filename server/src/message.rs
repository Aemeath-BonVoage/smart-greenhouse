//! MQTT 消息的格式，见 docs/protocol.md。仅列出后端使用的字段；缺少字段、分区数量不符或类型错误时视为异常消息
use serde::Deserialize;
use std::error::Error;

type Read<T> = Result<T, Box<dyn Error>>;

/// 时间 t 的上限，min，对应 2160 年；超出时视为无效
pub const LAST: u32 = 100_000_000;

/// 控制器每分钟上报的状态
#[derive(Deserialize)]
pub struct State {
    pub t: u32,
    pub set: Set,
    pub out: Out,
    pub zones: [Zone; 4],
}

#[derive(Deserialize)]
#[serde(rename_all = "UPPERCASE")]
pub struct Set {
    pub t: f64,
    pub rh: f64,
}

#[derive(Deserialize)]
#[serde(rename_all = "UPPERCASE")]
pub struct Out {
    pub t: f64,
    pub rh: f64,
    pub g: f64,
}

#[derive(Deserialize)]
pub struct Zone {
    #[serde(rename = "T")]
    pub t: f64,
    #[serde(rename = "RH")]
    pub rh: f64,
    #[serde(rename = "CO2")]
    pub co2: f64,
    pub soil: f64,
    #[serde(rename = "RHfix")]
    pub rh_fix: f64,
    #[serde(rename = "CO2fix")]
    pub co2_fix: f64,
    pub sd: f64,
    #[serde(default)]
    pub light: f64,
    #[serde(default)]
    pub lost: u8,
    #[serde(default)]
    pub guard: u8,
    pub u: [f64; 8],
}

/// 仿真提供的真值
#[derive(Deserialize)]
pub struct Truth {
    pub t: u32,
    pub zones: [Real; 4],
}

#[derive(Deserialize)]
pub struct Real {
    #[serde(rename = "T")]
    pub t: f64,
    #[serde(rename = "RH")]
    pub rh: f64,
    #[serde(rename = "CO2")]
    pub co2: f64,
    pub soil: f64,
}

/// 拒绝明显异常的数值，避免影响均值计算与推送文字
fn sane(t: u32, mut all: impl Iterator<Item = f64>) -> Result<(), &'static str> {
    if t > LAST || all.any(|x| x.abs() > 1e5) { Err("数值超出有效范围") } else { Ok(()) }
}

pub fn state(text: &str) -> Read<State> {
    let m: State = serde_json::from_str(text)?;
    let zones = m.zones.iter().flat_map(|z| [z.t, z.rh, z.co2, z.soil, z.rh_fix, z.co2_fix, z.sd, z.light].into_iter().chain(z.u));
    sane(m.t, zones.chain([m.set.t, m.set.rh, m.out.t, m.out.rh, m.out.g]))?;
    Ok(m)
}

pub fn truth(text: &str) -> Read<Truth> {
    let m: Truth = serde_json::from_str(text)?;
    sane(m.t, m.zones.iter().flat_map(|z| [z.t, z.rh, z.co2, z.soil]))?;
    Ok(m)
}

/// car/state 与 info 原样转发至客户端，此处仅校验格式
#[derive(Deserialize)]
#[allow(dead_code)]
struct Car {
    t: f64,
    x: f64,
    v: f64,
    state: String,
    zone: u8,
    id: i64,
}

#[derive(Deserialize)]
#[allow(dead_code)]
struct Info {
    version: String,
    chip: String,
    ip: String,
    boot: String,
}

pub fn car(text: &str) -> Read<()> {
    Ok(serde_json::from_str::<Car>(text).map(drop)?)
}

pub fn info(text: &str) -> Read<()> {
    Ok(serde_json::from_str::<Info>(text).map(drop)?)
}
