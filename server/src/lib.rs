//! 智慧大棚后端：接收 MQTT 数据并写入数据库，推送至客户端，将客户端指令转发至控制器。接口见 docs/protocol.md
pub mod alarm;
pub mod api;
pub mod auth;
pub mod command;
pub mod export;
pub mod firmware;
pub mod hub;
pub mod live;
pub mod message;
pub mod mqtt;
pub mod notify;
pub mod settings;
pub mod store;
pub mod upkeep;

use axum::Json;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use chrono::{DateTime, Local, SecondsFormat, Utc};
use serde_json::json;
use std::borrow::Cow;
use std::fmt;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::{Mutex, MutexGuard};

/// 向标准错误输出一行带时间的日志
#[macro_export]
macro_rules! log {
    ($($a:tt)*) => {{
        use std::io::Write;
        let _ = writeln!(std::io::stderr(), "{} {}", chrono::Local::now().format("%F %T"), format_args!($($a)*));
    }};
}

/// 请求被拒绝的 HTTP 状态码与提示文字
#[derive(Debug, Clone, PartialEq)]
pub struct Refuse(pub u16, pub Cow<'static, str>);
pub type Reply<T> = Result<T, Refuse>;

pub fn no<T>(code: u16, why: impl Into<Cow<'static, str>>) -> Reply<T> {
    Err(Refuse(code, why.into()))
}

impl fmt::Display for Refuse {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str(&self.1)
    }
}
impl std::error::Error for Refuse {}

impl IntoResponse for Refuse {
    fn into_response(self) -> Response {
        (StatusCode::from_u16(self.0).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR), Json(json!({"why": self.1}))).into_response()
    }
}

const BROKEN: Refuse = Refuse(500, Cow::Borrowed("服务器内部错误"));

impl From<rusqlite::Error> for Refuse {
    fn from(e: rusqlite::Error) -> Refuse {
        log!("数据库错误：{e}");
        BROKEN
    }
}

/// 获取互斥锁。持锁线程 panic 后仍可继续获取，避免单个错误使整个后端失效
pub fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// 执行 f 并捕获 panic，仅记录日志，避免所在线程终止
pub fn calm<T>(what: &str, f: impl FnOnce() -> T) -> Option<T> {
    catch_unwind(AssertUnwindSafe(f)).map_err(|_| log!("{what}时发生异常，已跳过")).ok()
}

// ---- 时间 ----
/// 当前本地时间自 1970 年起的分钟数，定义与大棚时间 t 相同
pub fn minute_now() -> u32 {
    (Local::now().naive_local().and_utc().timestamp() / 60) as u32
}

/// 将 Unix 时间（s）格式化为带时区的本地时间，如 2026-12-24T08:00:00+08:00
pub fn stamp(at: i64) -> String {
    DateTime::from_timestamp(at, 0).unwrap_or_default().with_timezone(&Local).to_rfc3339_opts(SecondsFormat::Secs, false)
}

/// 将大棚时间 t 转换为日期时间。t 已为当地时间，不再换算时区
pub fn date(t: u32) -> DateTime<Utc> {
    DateTime::from_timestamp(t as i64 * 60, 0).unwrap_or_default()
}
