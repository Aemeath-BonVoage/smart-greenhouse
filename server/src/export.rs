//! 导出 CSV 表格，每分钟每分区一行。按天查询、分块发送，内存占用不随天数增长，接收较慢时也不占用数据库连接
use crate::api::{App, aside};
use crate::date;
use crate::settings::Settings;
use axum::body::{Body, Bytes};
use futures_util::{StreamExt, stream};
use rusqlite::Row;
use rusqlite::types::ValueRef;
use std::fmt::Write;
use std::sync::Arc;

/// 表头。首字符为 BOM，供 Excel 识别 UTF-8 编码
const HEAD: &str = "\u{feff}时间,区号,区名,温度 ℃,湿度 %RH,湿度读数 %RH,CO₂ ppm,CO₂ 读数 ppm,土壤水分 %,当日累计光照 mol/m²,\
加热 0～1,风机 0～1,侧窗 0～1,CO₂ 补给 0～1,遮阳 0～1,喷雾 0～1,补光 0～1,滴灌 0～1,\
室外温度 ℃,室外湿度 %RH,日照 W/m²,设定温度 ℃,设定湿度 %RH\r\n";

pub fn csv(app: Arc<App>, house: String, settings: &Settings, from: u32, to: u32) -> Body {
    let names = Arc::new(settings.zones.each_ref().map(|z| cell(&z.name)));
    let days = stream::unfold(from, move |a| {
        let (app, house, names) = (app.clone(), house.clone(), names.clone());
        async move {
            if a > to {
                return None;
            }
            let b = to.min(a + 1439);
            let part = aside(move || {
                let mut text = String::new();
                app.store.table(&house, a, b, |r| line(&mut text, r, &names))?;
                Ok(Bytes::from(text))
            });
            Some((part.await, b + 1)) // 中途出错时断开连接，避免不完整的表格被当作完整结果
        }
    });
    Body::from_stream(stream::iter([Ok(Bytes::from(HEAD))]).chain(days))
}

fn line(text: &mut String, r: &Row, names: &[String; 4]) -> rusqlite::Result<()> {
    let zone: u8 = r.get(1)?;
    let _ = write!(text, "{},{zone},{}", date(r.get(0)?).format("%Y-%m-%d %H:%M"), names[zone as usize - 1]); // 写入 String 不会失败
    for i in 2..r.as_ref().column_count() {
        text.push(',');
        let _ = match r.get_ref(i)? {
            ValueRef::Real(x) => write!(text, "{x}"),
            ValueRef::Integer(x) => write!(text, "{x}"),
            _ => Ok(()),
        };
    }
    text.push_str("\r\n");
    Ok(())
}

/// 转义用户填写的文字。以 = + - @ 开头的内容会被 Excel 视为公式，前置单引号使其按文本处理
fn cell(s: &str) -> String {
    let safe = if s.starts_with(['=', '+', '-', '@']) { "'" } else { "" };
    format!("\"{safe}{}\"", s.replace('"', "\"\""))
}
