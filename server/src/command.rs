//! 控制指令与仿真指令的格式。此处仅校验格式，拒绝未知字段和类型错误；取值范围由控制器校验，不符合时返回原因
use crate::{Refuse, Reply, no};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::Value;

#[derive(Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase", deny_unknown_fields)]
pub enum Command {
    Plan {
        plan: Vec<(u32, f64, f64)>,
    },
    Device {
        zone: u32,
        device: Device,
        #[serde(deserialize_with = "given")]
        value: Option<f64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        minutes: Option<u32>,
    },
    Auto {},
    Car {
        zone: u32,
    },
    Update {},
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Device {
    Heat,
    Fan,
    Window,
    Co2,
    Shade,
    Mist,
    Lamp,
    Drip,
}

/// 允许为 null 但不可省略：省略通常是遗漏所致，不得视为“恢复自动控制”
fn given<'a, D: Deserializer<'a>>(d: D) -> Result<Option<f64>, D::Error> {
    Option::deserialize(d)
}

#[derive(Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "lowercase", deny_unknown_fields)]
pub enum Sim {
    Speed { value: f64 },
    Door { zone: u32, minutes: u32 },
    Splash { zone: u32, minutes: u32 },
    Jump { zone: u32, value: f64 },
    Mute { zone: u32, minutes: u32 },
    Swap { zone: u32, minutes: u32 },
}

pub fn read<T: DeserializeOwned>(body: Value) -> Reply<T> {
    serde_json::from_value(body).map_err(|e| Refuse(400, format!("指令格式错误：{e}").into()))
}

impl Command {
    /// 限制小数位数，使单条指令不超过控制器的接收缓冲区（固件中 COMMAND_MAX 为 384 字节）
    pub fn trim(mut self) -> Reply<Command> {
        let cut = |x: &mut f64, k: f64| *x = (*x * k).round() / k;
        match &mut self {
            Command::Plan { plan } if !(1..=6).contains(&plan.len()) => return no(400, "设定计划须为 1～6 个时段"),
            Command::Plan { plan } => plan.iter_mut().for_each(|(_, t, rh)| [t, rh].into_iter().for_each(|x| cut(x, 100.0))),
            Command::Device { value: Some(x), .. } => cut(x, 1000.0),
            _ => {}
        }
        Ok(self)
    }
}
