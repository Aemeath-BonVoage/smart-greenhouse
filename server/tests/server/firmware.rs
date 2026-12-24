//! 固件的校验、保存、下载与升级
use crate::rig::*;
use axum::http::StatusCode;
use sha2::{Digest, Sha256};

/// 构造一个有效的固件，长度为 size 字节
fn image(version: &str, size: usize) -> Vec<u8> {
    let mut b: Vec<u8> = (0..size).map(|i| (i % 251) as u8).collect();
    b[0] = 0xE9;
    b[23] = 1; // 附带 SHA-256
    b[0x20..0x24].copy_from_slice(&0xABCD_5432_u32.to_le_bytes());
    b[0x30..0x70].fill(0);
    b[0x30..0x30 + version.len()].copy_from_slice(version.as_bytes());
    b[0x50..0x5A].copy_from_slice(b"greenhouse");
    seal(b)
}

fn seal(mut b: Vec<u8>) -> Vec<u8> {
    let n = b.len() - 32;
    let sum = Sha256::digest(&b[..n]);
    b[n..].copy_from_slice(&sum);
    b
}

fn files(r: &Rig) -> usize {
    std::fs::read_dir(r.folder.join("firmware")).map_or(0, |d| d.count())
}

#[tokio::test]
async fn upload_download_and_update() {
    let r = Rig::new().await;
    assert_eq!(r.get("/api/firmware").await, Value::Null);
    let (code, m) = r.post("/api/commands", json!({"type": "update"})).await;
    assert!(code == 409 && m["why"].is_string());

    let b = image("1.2.0-rc.1", 5000);
    let (code, f) = r.call("POST", "/api/firmware", b.clone()).await;
    assert!(code == 200 && f["version"] == "1.2.0-rc.1" && f["size"] == 5000 && f["who"] == "管理员" && f["time"].is_string(), "{f}");
    let w = r.join("测试用户", "operator").await;
    assert_eq!(w.get("/api/firmware").await, f);

    assert_eq!(r.post("/api/commands", json!({"type": "update"})).await.0, 200);
    let c = r.sent().remove(0).1;
    let file = c["file"].as_str().unwrap();
    assert!(c["type"] == "update" && c["port"] == 8080 && c["version"] == "1.2.0-rc.1" && c.as_object().unwrap().len() == 5);
    assert!(file.len() < 64 && file.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'.')); // 符合控制器对文件名的限制
    let got = Request::get(format!("/firmware/{file}")).body(Body::empty()).unwrap(); // 控制器下载时不携带令牌
    let got = r.web.clone().oneshot(got).await.unwrap();
    assert_eq!((got.status(), got.headers()["content-length"].to_str().unwrap()), (StatusCode::OK, "5000"));
    assert_eq!(to_bytes(got.into_body(), 9999).await.unwrap(), b);

    let log = w.get("/api/commands").await;
    assert_eq!(log[0]["command"], json!({"type": "update", "version": "1.2.0-rc.1"})); // 凭文件名即可下载，因此不写入操作记录
    assert_eq!(log[2]["command"], json!({"type": "firmware", "version": "1.2.0-rc.1", "size": 5000}));
    assert!(!log.to_string().contains(file) && !f.to_string().contains(file));
    r.hear("online/esp32", "0");
    assert_eq!(r.post("/api/commands", json!({"type": "update"})).await.0, 503);
}

#[tokio::test]
async fn invalid_firmware_is_rejected() {
    let r = Rig::new().await;
    let change = |f: fn(&mut Vec<u8>)| {
        let mut b = image("1.2.0", 5000);
        f(&mut b);
        b
    };
    let all: [(&str, Vec<u8>); 12] = [
        ("空文件", vec![]),
        ("长度不足", vec![0xE9; 50]),
        ("HTML 文件", b"<html>".repeat(100)),
        ("首字节错误", change(|b| b[0] = 0xEA)),
        ("应用描述标记错误", seal(change(|b| b[0x21] = 0))),
        ("其他项目的固件", seal(change(|b| b[0x50] = b'x'))),
        ("项目名不完全一致", seal(change(|b| b[0x5A] = b'2'))),
        ("版本号为空", seal(change(|b| b[0x30..0x50].fill(0)))),
        ("版本号含非法字符", seal(change(|b| b[0x31] = b'/'))),
        ("版本号无结束符", seal(change(|b| b[0x30..0x50].fill(b'1')))),
        ("单字节损坏", change(|b| b[3000] ^= 1)),
        ("文件不完整", change(|b| b.truncate(4000))),
    ];
    for (what, b) in all {
        let (code, m) = r.call("POST", "/api/firmware", b).await;
        assert!(code == 400 && m["why"].is_string(), "{what} {code}");
    }
    assert_eq!(files(&r), 0);
    let mut plain = image("1.2.0", 5000); // 未附带 SHA-256 的固件不做该项校验
    (plain[23], plain[3000]) = (0, 7);
    assert_eq!(r.call("POST", "/api/firmware", plain).await.0, 200);
}

#[tokio::test]
async fn firmware_size_is_limited_to_2_mb() {
    let r = Rig::new().await;
    assert_eq!(r.call("POST", "/api/firmware", image("1.0.0", 2 << 20)).await.0, 200);
    let (code, m) = r.call("POST", "/api/firmware", image("1.0.0", (2 << 20) + 1)).await;
    assert!(code == 413 && m["why"].as_str().unwrap().contains("2 MB"));
}

#[tokio::test]
async fn only_last_five_files_are_kept_and_served() {
    let r = Rig::new().await;
    let mut names = vec![];
    for i in 0..7 {
        assert_eq!(r.call("POST", "/api/firmware", image(&format!("1.0.{i}"), 1000)).await.0, 200);
        r.post("/api/commands", json!({"type": "update"})).await;
        names.push(r.sent().remove(0).1["file"].as_str().unwrap().to_string());
    }
    assert_eq!((files(&r), r.get("/api/firmware").await["version"].as_str().unwrap()), (5, "1.0.6"));
    for (i, name) in names.iter().enumerate() {
        assert_eq!(r.ask("GET", &format!("/firmware/{name}"), "").await.status().as_u16(), if i < 2 { 404 } else { 200 });
    }
    for path in ["/firmware/", "/firmware/x.bin", "/firmware/..%2Fgreenhouse.db", "/firmware/..%5Cgreenhouse.db", "/firmware/%2E%2E%2Fgreenhouse.db", "/firmware/%FF"] {
        assert_eq!(r.ask("GET", path, "").await.status().as_u16(), 404, "{path}");
    }
}
