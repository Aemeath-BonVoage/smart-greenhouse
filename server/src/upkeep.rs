//! 运行维护：每分钟将数据落盘，每天备份并清理过期的分钟数据
use crate::hub::Hub;
use crate::store::Store;
use crate::{calm, log};
use std::error::Error;
use std::sync::Arc;
use std::thread;
use std::time::Duration;

const COPIES: usize = 7; // 保留的备份份数

/// 在独立线程中运行，每小时检查一次是否需要备份和清理。keep 为分钟数据的保留天数
pub fn start(store: Arc<Store>, hub: Arc<Hub>, keep: u32) {
    thread::spawn(move || {
        for minute in (0..60).cycle() {
            if minute == 0 {
                if let Some(Err(e)) = calm("备份", || backup(&store)) {
                    log!("备份失败，一小时后重试：{e}");
                }
                if let Some(Err(e)) = calm("清理历史数据", || trim(&store, &hub, keep)) {
                    log!("历史数据清理失败，一小时后重试：{e}");
                }
            }
            if let Some(Err(e)) = calm("落盘", || store.flush()) {
                log!("数据落盘失败，一分钟后重试：{e}");
            }
            thread::sleep(Duration::from_secs(60));
        }
    });
}

/// 每天备份一份，保留最近若干份。先写入 .part 文件，落盘后再重命名，避免将不完整的文件当作有效备份
pub fn backup(store: &Store) -> Result<(), Box<dyn Error>> {
    let folder = store.beside("backup");
    std::fs::create_dir_all(&folder)?;
    let stem = store.name();
    let today = folder.join(format!("{stem}-{}.db", chrono::Local::now().format("%Y-%m-%d")));
    if today.exists() {
        return Ok(());
    }
    let part = folder.join(format!("{stem}.part"));
    let _ = std::fs::remove_file(&part); // 清除上次未完成的临时文件，不存在时忽略
    store.copy_to(&part)?;
    std::fs::File::options().write(true).open(&part)?.sync_all()?;
    std::fs::rename(&part, &today)?;
    // 仅清理按日期命名的自动备份，保留人工放入的文件
    let ours = |name: &str| {
        name.strip_prefix(&format!("{stem}-")).and_then(|s| s.strip_suffix(".db")).is_some_and(|d| d.len() == 10 && d.bytes().all(|b| b.is_ascii_digit() || b == b'-'))
    };
    let mut old: Vec<_> = std::fs::read_dir(&folder)?.filter_map(|f| f.ok()?.file_name().into_string().ok()).filter(|n| ours(n)).collect();
    old.sort();
    for name in old.iter().rev().skip(COPIES) {
        std::fs::remove_file(folder.join(name))?;
    }
    log!("备份完成：{}", today.display());
    Ok(())
}

/// 每次删除一天的数据，其间短暂停顿，避免阻塞新数据写入
pub fn trim(store: &Store, hub: &Hub, keep: u32) -> Result<(), Box<dyn Error>> {
    for (house, now) in hub.clocks() {
        let before = now.saturating_sub(keep.saturating_mul(1440));
        while store.trim(&house, before)? {
            thread::sleep(Duration::from_millis(20));
        }
    }
    Ok(())
}
