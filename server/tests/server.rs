//! 后端集成测试，按功能分文件，公用的测试环境在 rig.rs。性能测试需独占运行，单独放在 speed.rs
#[path = "server/account.rs"]
mod account;
#[path = "server/alarm.rs"]
mod alarm;
#[path = "server/command.rs"]
mod command;
#[path = "server/data.rs"]
mod data;
#[path = "server/firmware.rs"]
mod firmware;
#[path = "server/live.rs"]
mod live;
#[path = "server/rig.rs"]
mod rig;
#[path = "server/robot.rs"]
mod robot;
#[path = "server/settings.rs"]
mod settings;
#[path = "server/upkeep.rs"]
mod upkeep;
