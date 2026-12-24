//! 控制器固件：校验并保存，供控制器下载
use crate::auth::{hex, random};
use crate::store::{Firmware, Store};
use crate::{BROKEN, Refuse, Reply, log, no, stamp};
use sha2::{Digest, Sha256};

pub const MOST: usize = 2 << 20;
const KEEP: i64 = 5; // 保留的固件数量

/// 校验是否为本项目的固件，通过时返回版本号。前 0x70 字节的格式见 ESP-IDF 的 esp_image_header_t 和 esp_app_desc_t
pub fn version(b: &[u8]) -> Reply<String> {
    const OTHER: &str = "文件不是本控制器的固件";
    let word = |at: usize| b[at..at + 32].split(|&c| c == 0).next().unwrap_or_default();
    if b.len() < 0x90 || b[0] != 0xE9 || b[0x20..0x24] != 0xABCD_5432_u32.to_le_bytes() || word(0x50) != b"greenhouse" {
        return no(400, OTHER);
    }
    let v = word(0x30);
    if !(1..32).contains(&v.len()) || !v.iter().all(|c| c.is_ascii_alphanumeric() || b".-".contains(c)) {
        return no(400, "固件版本号只能包含字母、数字、点和连字符");
    }
    let (body, sum) = b.split_at(b.len() - 32);
    if b[23] == 1 && Sha256::digest(body)[..] != *sum {
        return no(400, "固件校验失败，请重新上传");
    }
    Ok(String::from_utf8_lossy(v).into())
}

/// 保存新固件，并删除超出保留数量的旧固件
pub fn save(store: &Store, b: &[u8], who: &str) -> Reply<Firmware> {
    let version = version(b)?;
    let folder = store.beside("firmware");
    let file = format!("{}.bin", hex(&random::<12>()?)); // 下载无需登录，由随机文件名防止猜测
    let write = || std::fs::create_dir_all(&folder).and_then(|()| std::fs::write(folder.join(&file), b));
    write().map_err(|e| {
        log!("固件写入失败：{e}");
        Refuse(BROKEN.0, "固件保存失败，请检查磁盘空间".into())
    })?;
    let one = Firmware { file, version, size: b.len() as i64, time: stamp(chrono::Utc::now().timestamp()), who: who.into() };
    for old in store.add_firmware(&one, KEEP)? {
        let _ = std::fs::remove_file(folder.join(old)); // 删除失败仅占用磁盘空间，可忽略
    }
    Ok(one)
}
