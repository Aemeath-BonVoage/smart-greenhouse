//! 数据存储，包含全部 SQL 语句
use crate::alarm::{Alarm, Kind};
use crate::auth::Role;
use crate::message::{State, Truth};
use crate::{lock, stamp};
use rusqlite::types::Type;
use rusqlite::{Connection, OpenFlags, OptionalExtension, Result, Row, ToSql, params};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::error::Error;
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex, MutexGuard};

/// 数据库结构的升级步骤。已完成的步数记录在 user_version 中，打开时执行其余步骤。结构变更须在末尾追加，不得修改已有步骤
const STEPS: [&str; 1] = [include_str!("schema.sql")];

pub const POINTS: u32 = 1500; // 单次查询曲线返回的点数上限
const SENSE: &str = "temp, rh, co2, soil, rh_fix, co2_fix";
const RH_FIX: usize = 4; // rh_fix 在 SENSE 中的序号
const DEVICES: &str = "heat, fan, side_window, gas, shade, mist, lamp, drip";
const RUNNING: f64 = 0.005; // 开度不低于该值时计为运行，与网页端一致
const TRUTH: &str = "true_temp, true_rh, true_co2, true_soil";
const OUT: &str = "out_temp, out_rh, out_sun, set_temp, set_rh";
/// 待用户处理的报警。传感器偏差报警为提示级，恢复后无需处理
const UNSEEN: &str = "(seen IS NULL AND (ended IS NULL OR kind <> 'bias'))";

/// 生成插入或更新语句。真值与读数先后到达，先到者新建一行，后到者补全；重复数据覆盖原值
fn upsert(table: &str, keys: &str, columns: &str) -> String {
    let marks = vec!["?"; keys.matches(',').count() + columns.matches(',').count() + 2].join(", ");
    let set: Vec<_> = columns.split(", ").map(|c| format!("{c} = excluded.{c}")).collect();
    format!("INSERT INTO {table} ({keys}, {columns}) VALUES ({marks}) ON CONFLICT ({keys}) DO UPDATE SET {}", set.join(", "))
}

static SAVE_MINUTE: LazyLock<String> = LazyLock::new(|| upsert("minute", "house, t", OUT));
static SAVE_ZONE: LazyLock<String> = LazyLock::new(|| upsert("zone_minute", "house, zone, t", &format!("{SENSE}, light, {DEVICES}")));
static SAVE_TRUTH: LazyLock<String> = LazyLock::new(|| upsert("zone_minute", "house, zone, t", TRUTH));

/// 单个分区一天的统计。通信中断期间读数为空，不参与统计；开度与光照仍然有效
static DAY: LazyLock<String> = LazyLock::new(|| {
    let range = |c: &str| format!("MIN({c}), AVG({c}), MAX({c})");
    let hours: Vec<_> = DEVICES.split(", ").map(|d| format!("SUM({d}) / 60")).collect();
    format!(
        "SELECT COUNT(heat), COUNT(temp), SUM(rh_fix > ?), MAX(light), {}, {}, {}, {} FROM zone_minute WHERE house = ? AND zone = ? AND t BETWEEN ? AND ?",
        range("temp"),
        range("rh_fix"),
        range("co2_fix"),
        hours.join(", ")
    )
});

#[derive(Clone, Serialize)]
pub struct Firmware {
    #[serde(skip)]
    pub file: String, // 凭文件名即可下载，不返回至客户端
    pub version: String,
    pub size: i64,
    pub time: String,
    pub who: String,
}

#[derive(Serialize)]
pub struct Note {
    pub id: i64,
    pub t: u32,
    pub zone: u8,
    pub kind: NoteKind,
    pub text: String,
    pub who: String,
}

#[derive(Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum NoteKind {
    Water,
    Feed,
    Spray,
    Plant,
    Harvest,
    Other,
}

/// 数据库中的大棚记录
pub struct Saved {
    pub id: String,
    pub settings: String,
    pub state: Option<String>,
    pub info: Option<String>,
}

pub struct Store {
    path: PathBuf,
    db: Mutex<Connection>,           // 唯一的写连接
    readers: Mutex<Vec<Connection>>, // 空闲的只读连接。读写互不阻塞，长时间查询不影响写入
}

impl Store {
    /// 采用 WAL 模式：读写可并行，进程被强制终止时已提交的数据不丢失
    pub fn open(path: &Path) -> Result<Store, Box<dyn Error>> {
        if let Some(folder) = path.parent() {
            let _ = std::fs::create_dir_all(folder); // 创建失败时，由下一条语句报错
        }
        let mut db = Connection::open(path)?;
        db.pragma_update(None, "journal_mode", "WAL")?;
        db.pragma_update(None, "synchronous", "NORMAL")?;
        db.pragma_update(None, "wal_autocheckpoint", 4000)?; // WAL 达到 16 MB 时合并，写入速度较默认的 4 MB 提高约 50%
        db.pragma_update(None, "journal_size_limit", 64 << 20)?;
        upgrade(&mut db, &STEPS)?;
        db.execute("UPDATE command SET ok = 0, why = '服务器重启，未收到控制器响应' WHERE ok IS NULL", [])?;
        Ok(Store { path: path.into(), db: Mutex::new(db), readers: Mutex::default() })
    }

    /// 与数据库文件位于同一目录的路径
    pub fn beside(&self, name: &str) -> PathBuf {
        self.path.with_file_name(name)
    }

    /// 数据库文件名，不含扩展名
    pub fn name(&self) -> String {
        self.path.file_stem().unwrap_or_default().to_string_lossy().into()
    }

    fn db(&self) -> MutexGuard<'_, Connection> {
        lock(&self.db)
    }

    fn read<T>(&self, f: impl FnOnce(&Connection) -> Result<T>) -> Result<T> {
        let idle = lock(&self.readers).pop();
        let db = match idle {
            Some(db) => db,
            None => Connection::open_with_flags(&self.path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?,
        };
        let r = f(&db)?;
        let mut idle = lock(&self.readers);
        if idle.len() < 8 {
            idle.push(db);
        }
        Ok(r)
    }

    fn list<T>(&self, sql: &str, p: &[&dyn ToSql], each: fn(&Row) -> Result<T>) -> Result<Vec<T>> {
        self.read(|db| db.prepare_cached(sql)?.query_map(p, each)?.collect())
    }

    fn write(&self, sql: &str, p: &[&dyn ToSql]) -> Result<usize> {
        self.db().prepare_cached(sql)?.execute(p)
    }

    /// 将已提交的数据同步至磁盘。逐条同步速度过慢，因此定期执行，意外断电时最多丢失一个周期内的数据
    pub fn flush(&self) -> Result<()> {
        self.db().query_row("PRAGMA wal_checkpoint", [], |_| Ok(()))
    }

    /// 退出前调用：等待当前写入完成并合并 WAL，此后不再释放写锁，禁止继续写入
    pub fn close(&self) {
        let db = self.db();
        let _ = db.query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |_| Ok(()));
        std::mem::forget(db);
    }

    /// 复制整个数据库，期间不阻塞写入
    pub fn copy_to(&self, path: &Path) -> Result<()> {
        self.read(|db| db.execute("VACUUM INTO ?", [path.to_string_lossy()]).map(drop))
    }

    // ---- 大棚 ----
    pub fn houses(&self) -> Result<Vec<Saved>> {
        self.list("SELECT id, settings, state, info FROM house ORDER BY n", &[], |r| Ok(Saved { id: r.get(0)?, settings: r.get(1)?, state: r.get(2)?, info: r.get(3)? }))
    }

    pub fn add_house(&self, id: &str, settings: &str) -> Result<()> {
        self.write("INSERT INTO house (id, settings) VALUES (?, ?)", params![id, settings]).map(drop)
    }

    /// 删除大棚。分钟数据量较大，须先调用 trim 分批删除
    pub fn drop_house(&self, id: &str) -> Result<()> {
        let mut db = self.db();
        let tx = db.transaction()?;
        for table in ["minute", "event", "alarm", "command", "note"] {
            tx.execute(&format!("DELETE FROM {table} WHERE house = ?"), [id])?;
        }
        tx.execute("DELETE FROM house WHERE id = ?", [id])?;
        tx.commit()
    }

    pub fn save_settings(&self, id: &str, settings: &str) -> Result<()> {
        self.write("UPDATE house SET settings = ? WHERE id = ?", params![settings, id]).map(drop)
    }

    pub fn save_info(&self, id: &str, info: &str) -> Result<()> {
        self.write("UPDATE house SET info = ? WHERE id = ?", params![info, id]).map(drop)
    }

    // ---- 分钟数据 ----
    /// 保存一分钟的数据。text 为原文，记为该大棚的最新状态；续传的历史数据为 None
    pub fn save_state(&self, house: &str, m: &State, text: Option<&str>) -> Result<()> {
        let mut db = self.db();
        let tx = db.transaction()?;
        tx.prepare_cached(&SAVE_MINUTE)?.execute(params![house, m.t, m.out.t, m.out.rh, m.out.g, m.set.t, m.set.rh])?;
        for (zone, z) in (1..).zip(&m.zones) {
            // 通信中断期间上报的是过期读数，不予保存
            let sense = [z.t, z.rh, z.co2, z.soil, z.rh_fix, z.co2_fix].map(|x| (z.lost == 0).then_some(x));
            let mut row: Vec<&dyn ToSql> = vec![&house, &zone, &m.t];
            row.extend(sense.iter().map(|x| x as &dyn ToSql));
            row.push(&z.light);
            row.extend(z.u.iter().map(|x| x as &dyn ToSql));
            tx.prepare_cached(&SAVE_ZONE)?.execute(&row[..])?;
        }
        if let Some(text) = text {
            tx.prepare_cached("UPDATE house SET state = ? WHERE id = ?")?.execute([text, house])?;
        }
        tx.commit()
    }

    pub fn save_truth(&self, house: &str, m: &Truth) -> Result<()> {
        let mut db = self.db();
        let tx = db.transaction()?;
        for (zone, z) in (1..).zip(&m.zones) {
            tx.prepare_cached(&SAVE_TRUTH)?.execute(params![house, zone, m.t, z.t, z.rh, z.co2, z.soil])?;
        }
        tx.commit()
    }

    /// 仿真时间回退至 t 时，删除上一次运行在 t 之后产生的数据，农事记录保留。shared：一并删除不属于具体大棚的操作记录
    pub fn rewind(&self, house: &str, t: u32, shared: bool) -> Result<()> {
        let mut db = self.db();
        let tx = db.transaction()?;
        tx.execute("DELETE FROM minute WHERE house = ? AND t > ?", params![house, t])?;
        tx.execute("DELETE FROM zone_minute WHERE house = ? AND zone IN (1, 2, 3, 4) AND t > ?", params![house, t])?;
        for table in ["event", "alarm", "command"] {
            tx.execute(&format!("DELETE FROM {table} WHERE house = ? AND t > ?"), params![house, t])?;
        }
        if shared {
            tx.execute("DELETE FROM command WHERE house = '' AND t > ?", [t])?;
        }
        tx.execute("UPDATE alarm SET ended = ?2 WHERE house = ?1 AND ended > ?2", params![house, t])?;
        tx.commit()
    }

    /// 删除 before 之前的分钟数据，每次最多一天；可能仍有剩余时返回 true
    pub fn trim(&self, house: &str, before: u32) -> Result<bool> {
        let mut db = self.db();
        let tx = db.transaction()?;
        let mut more = false;
        let zones = (1..=4).map(|z| format!("zone_minute WHERE house = ?1 AND zone = {z}"));
        for part in zones.chain(["minute WHERE house = ?1".into()]) {
            let first: Option<u32> = tx.query_row(&format!("SELECT MIN(t) FROM {part}"), [house], |r| r.get(0))?;
            if let Some(first) = first.filter(|&t| t < before) {
                tx.execute(&format!("DELETE FROM {part} AND t < ?2"), params![house, before.min(first + 1440)])?;
                more = true;
            }
        }
        tx.commit()?;
        Ok(more)
    }

    /// 单个分区一段时间的数据，按列返回。点数超过上限时，每 k 分钟取平均合并为一个点。
    /// stats 由合并前的逐分钟数据统计，wet 为湿度报警阈值
    pub fn history(&self, house: &str, zone: u32, from: u32, to: u32, wet: f64) -> Result<Value> {
        self.read(|db| {
            // 按实际有数据的时段确定合并间隔：客户端查询全部数据时 from 为 0
            let end = |f: &str| -> Result<Option<u32>> {
                db.prepare_cached(&format!("SELECT {f}(t) FROM zone_minute WHERE house = ? AND zone = ? AND t BETWEEN ? AND ?"))?
                    .query_row(params![house, zone, from, to], |r| r.get(0))
            };
            let (from, to) = (end("MIN")?.unwrap_or(from), end("MAX")?.unwrap_or(from));
            let k = (to - from) / (POINTS - 1) + 1;
            let mut q = db.prepare_cached(&format!(
                "SELECT z.t, {SENSE}, {DEVICES}, {OUT}, {TRUTH} FROM zone_minute z LEFT JOIN minute m ON m.house = z.house AND m.t = z.t
                 WHERE z.house = ? AND z.zone = ? AND z.t BETWEEN ? AND ? ORDER BY z.t"
            ))?;
            // 各列各点的累加和与有效个数。在此聚合比由数据库分组快数倍，后者须先对所有行排序
            let (mut t, mut c) = (vec![], vec![vec![]; q.column_count() - 1]);
            // 前 6 列为传感器数据，统计最低值、累加和、最高值与有效个数；其后 8 列为设备开度，统计运行分钟数
            let mut sense = [(f64::INFINITY, 0.0, f64::NEG_INFINITY, 0); 6];
            let (mut on, mut over) = ([0; 8], 0);
            let mut rows = q.query(params![house, zone, from, to])?;
            while let Some(r) = rows.next()? {
                let at = r.get::<_, u32>(0)? / k * k;
                if t.last() != Some(&at) {
                    t.push(at);
                    c.iter_mut().for_each(|c| c.push((0.0, 0)));
                }
                for (j, c) in (1..).zip(&mut c) {
                    if let (Some(x), Some((sum, n))) = (r.get::<_, Option<f64>>(j)?, c.last_mut()) {
                        (*sum, *n) = (*sum + x, *n + 1);
                        if let Some(s) = sense.get_mut(j - 1) {
                            *s = (s.0.min(x), s.1 + x, s.2.max(x), s.3 + 1);
                            over += (j - 1 == RH_FIX && x > wet) as u32;
                        } else if let Some(on) = on.get_mut(j - 7) {
                            *on += (x >= RUNNING) as u32;
                        }
                    }
                }
            }
            let mean = |&(sum, n): &(f64, u32)| (n > 0).then(|| round(sum / n as f64));
            let c: Vec<Vec<_>> = c.iter().map(|c| c.iter().map(mean).collect()).collect();
            let range = |i: usize| match sense[i] {
                (_, _, _, 0) => Value::Null,
                (low, sum, high, n) => json!([round(low), round(sum / n as f64), round(high)]),
            };
            Ok(json!({
                "t": t, "T": c[0], "RH": c[1], "CO2": c[2], "soil": c[3], "RHfix": c[4], "CO2fix": c[5], "u": c[6..14],
                "out": {"T": c[14], "RH": c[15], "G": c[16]}, "set": {"T": c[17], "RH": c[18]},
                "truth": {"T": c[19], "RH": c[20], "CO2": c[21], "soil": c[22]},
                "stats": {"T": range(0), "RH": range(RH_FIX), "CO2": range(5), "soil": range(3), "wet": over, "on": on},
            }))
        })
    }

    /// 日报。wet 为湿度报警阈值；无数据的日期不返回。按分区逐日查询，速度约为由数据库分组的 2 倍
    pub fn days(&self, house: &str, from: u32, to: u32, wet: f64) -> Result<Vec<Value>> {
        self.read(|db| {
            let mut q = db.prepare_cached(&DAY)?;
            let mut days = vec![];
            for day in from..=to {
                let start = day as i64 * 1440;
                let mut any = false;
                let zones: Vec<_> = (1..=4)
                    .map(|zone| {
                        q.query_row(params![wet, house, zone, start, start + 1439], |r| {
                            any |= r.get::<_, u32>(0)? > 0;
                            let minutes: u32 = r.get(1)?;
                            let x = |i| r.get::<_, Option<f64>>(i).map(|x| x.map(round));
                            let range = |i| Ok::<_, rusqlite::Error>(if minutes > 0 { json!([x(i)?, x(i + 1)?, x(i + 2)?]) } else { Value::Null });
                            let hours = (13..21).map(|i| Ok(x(i)?.unwrap_or(0.0))).collect::<Result<Vec<_>>>()?;
                            Ok(json!({
                                "minutes": minutes, "T": range(4)?, "RH": range(7)?, "CO2": range(10)?,
                                "wet": r.get::<_, Option<u32>>(2)?.unwrap_or(0), "light": x(3)?.unwrap_or(0.0), "hours": hours,
                            }))
                        })
                    })
                    .collect::<Result<_>>()?;
                if any {
                    days.push(json!({"day": day, "zones": zones}));
                }
            }
            Ok(days)
        })
    }

    /// 供导出使用，逐行回调。前两列为 t 和区号，其余列的顺序与 export.rs 中的表头一致
    pub fn table(&self, house: &str, from: u32, to: u32, mut each: impl FnMut(&Row) -> Result<()>) -> Result<()> {
        self.read(|db| {
            let mut q = db.prepare_cached(&format!(
                "SELECT z.t, z.zone, temp, rh_fix, rh, co2_fix, co2, soil, light, {DEVICES}, {OUT} FROM zone_minute z LEFT JOIN minute m ON m.house = z.house AND m.t = z.t
                 WHERE z.house = ? AND z.zone IN (1, 2, 3, 4) AND z.t BETWEEN ? AND ? AND heat IS NOT NULL ORDER BY z.t, z.zone"
            ))?;
            let mut rows = q.query(params![house, from, to])?;
            while let Some(r) = rows.next()? {
                each(r)?;
            }
            Ok(())
        })
    }

    // ---- 事件 ----
    /// 返回流水号；内容相同的事件已存在时返回 None
    pub fn add_event(&self, house: &str, t: u32, content: &str) -> Result<Option<i64>> {
        let db = self.db();
        let n = db.prepare_cached("INSERT OR IGNORE INTO event (house, t, content) VALUES (?, ?, ?)")?.execute(params![house, t, content])?;
        Ok((n > 0).then(|| db.last_insert_rowid()))
    }

    pub fn events(&self, house: &str, before: i64, limit: u32) -> Result<Vec<Value>> {
        self.list("SELECT n, content FROM event WHERE house = ? AND n < ? ORDER BY n DESC LIMIT ?", params![house, before, limit], |r| {
            let mut e = content(r)?;
            e["n"] = r.get::<_, i64>("n")?.into();
            Ok(e)
        })
    }

    // ---- 报警 ----
    pub fn add_alarm(&self, house: &str, (kind, zone): (Kind, u8), t: u32, worst: Option<f64>, bound: Option<f64>) -> Result<Alarm> {
        self.db()
            .prepare_cached("INSERT INTO alarm (house, kind, zone, t, worst, bound) VALUES (?, ?, ?, ?, ?, ?) RETURNING *")?
            .query_row(params![house, word(kind), zone, t, worst, bound], alarm)
    }

    pub fn worse(&self, id: i64, worst: f64) -> Result<Alarm> {
        self.db().prepare_cached("UPDATE alarm SET worst = ? WHERE id = ? RETURNING *")?.query_row(params![worst, id], alarm)
    }

    pub fn end_alarm(&self, id: i64, t: u32) -> Result<Alarm> {
        self.db().prepare_cached("UPDATE alarm SET ended = MAX(t, ?) WHERE id = ? RETURNING *")?.query_row(params![t, id], alarm)
    }

    pub fn new_bound(&self, id: i64, bound: Option<f64>) -> Result<Alarm> {
        self.db().prepare_cached("UPDATE alarm SET bound = ? WHERE id = ? RETURNING *")?.query_row(params![bound, id], alarm)
    }

    /// 标记为已处理，返回本次标记的报警；id 为 None 时标记全部
    pub fn see_alarms(&self, house: &str, id: Option<i64>, who: &str) -> Result<Vec<Alarm>> {
        let db = self.db();
        let mut q = db.prepare_cached("UPDATE alarm SET seen = ?1 WHERE house = ?2 AND seen IS NULL AND (?3 IS NULL OR id = ?3) RETURNING *")?;
        q.query_map(params![who, house, id], alarm)?.collect()
    }

    pub fn has_alarm(&self, house: &str, id: i64) -> Result<bool> {
        self.read(|db| db.prepare_cached("SELECT EXISTS (SELECT 1 FROM alarm WHERE house = ? AND id = ?)")?.query_row(params![house, id], |r| r.get(0)))
    }

    pub fn alarms(&self, house: &str, before: i64, limit: u32) -> Result<Vec<Alarm>> {
        self.list("SELECT * FROM alarm WHERE house = ? AND id < ? ORDER BY id DESC LIMIT ?", params![house, before, limit], alarm)
    }

    /// 未恢复的报警
    pub fn open_alarms(&self, house: &str) -> Result<Vec<Alarm>> {
        self.list("SELECT * FROM alarm WHERE house = ? AND ended IS NULL", params![house], alarm)
    }

    /// 未恢复或未处理的报警，最多返回 200 条，未恢复的优先，其次为最近的
    pub fn live_alarms(&self, house: &str) -> Result<Vec<Alarm>> {
        let sql = format!("SELECT * FROM alarm WHERE house = ? AND (ended IS NULL OR {UNSEEN}) ORDER BY ended IS NULL DESC, id DESC LIMIT 200");
        let mut all = self.list(&sql, params![house], alarm)?;
        all.sort_by_key(|a| -a.id);
        Ok(all)
    }

    /// 各大棚未处理的报警数量
    pub fn unseen(&self) -> Result<HashMap<String, u32>> {
        Ok(self.list(&format!("SELECT house, COUNT(*) FROM alarm WHERE {UNSEEN} GROUP BY house"), &[], |r| Ok((r.get(0)?, r.get(1)?)))?.into_iter().collect())
    }

    // ---- 操作记录 ----
    /// house 为空表示与具体大棚无关，在所有大棚中可见；ok 为 None 表示等待控制器响应
    pub fn add_command(&self, house: &str, t: Option<u32>, who: &str, content: &Value, ok: Option<bool>) -> Result<i64> {
        let time = stamp(chrono::Utc::now().timestamp());
        let db = self.db();
        db.prepare_cached("INSERT INTO command (house, t, time, who, content, ok) VALUES (?, ?, ?, ?, ?, ?)")?.execute(params![
            house,
            t,
            time,
            who,
            content.to_string(),
            ok
        ])?;
        Ok(db.last_insert_rowid())
    }

    /// 记录控制器的响应。因超时记为失败的，以迟到的响应为准；已成功的不再更改
    pub fn answer(&self, house: &str, id: i64, ok: bool, why: Option<&str>) -> Result<bool> {
        Ok(self.write("UPDATE command SET ok = ?, why = ? WHERE id = ? AND house = ? AND ok IS NOT 1", params![ok, why, id, house])? > 0)
    }

    /// 记为失败；已有响应的不更改
    pub fn give_up(&self, id: i64, why: &str) -> Result<bool> {
        Ok(self.write("UPDATE command SET ok = 0, why = ? WHERE id = ? AND ok IS NULL", params![why, id])? > 0)
    }

    pub fn command(&self, id: i64) -> Result<Option<Value>> {
        Ok(self.list("SELECT * FROM command WHERE id = ?", params![id], command)?.pop())
    }

    pub fn commands(&self, house: &str, before: i64, limit: u32) -> Result<Vec<Value>> {
        self.list("SELECT * FROM command WHERE house IN (?, '') AND id < ? ORDER BY id DESC LIMIT ?", params![house, before, limit], command)
    }

    // ---- 农事记录 ----
    pub fn add_note(&self, house: &str, n: &Note) -> Result<i64> {
        let db = self.db();
        db.execute("INSERT INTO note (house, t, zone, kind, text, who) VALUES (?, ?, ?, ?, ?, ?)", params![house, n.t, n.zone, word(n.kind), n.text, n.who])?;
        Ok(db.last_insert_rowid())
    }

    /// 按作业时间而非录入时间排序，补录的记录归入实际作业日期
    pub fn notes(&self, house: &str, before: Option<i64>, limit: u32) -> Result<Vec<Note>> {
        self.list(
            "SELECT * FROM note WHERE house = ?1 AND text IS NOT NULL AND (?2 IS NULL OR (t, id) < (SELECT t, id FROM note WHERE id = ?2)) ORDER BY t DESC, id DESC LIMIT ?3",
            params![house, before, limit],
            |r| {
                let kind = unword(r, "kind")?;
                Ok(Note { id: r.get("id")?, t: r.get("t")?, zone: r.get("zone")?, kind, text: r.get("text")?, who: r.get("who")? })
            },
        )
    }

    /// 记录的添加人
    pub fn note_by(&self, house: &str, id: i64) -> Result<Option<String>> {
        Ok(self.list("SELECT who FROM note WHERE house = ? AND id = ? AND text IS NOT NULL", params![house, id], |r| r.get(0))?.pop())
    }

    pub fn drop_note(&self, id: i64) -> Result<()> {
        self.write("UPDATE note SET text = NULL WHERE id = ?", params![id]).map(drop)
    }

    // ---- 固件 ----
    /// 返回超出保留数量、可以删除的文件
    pub fn add_firmware(&self, f: &Firmware, keep: i64) -> Result<Vec<String>> {
        let db = self.db();
        db.execute("INSERT INTO firmware (file, version, size, time, who) VALUES (?, ?, ?, ?, ?)", params![f.file, f.version, f.size, f.time, f.who])?;
        let mut q = db.prepare("DELETE FROM firmware WHERE n <= (SELECT n FROM firmware ORDER BY n DESC LIMIT 1 OFFSET ?) RETURNING file")?;
        q.query_map([keep], |r| r.get(0))?.collect()
    }

    pub fn firmware(&self) -> Result<Option<Firmware>> {
        let one = |r: &Row| Ok(Firmware { file: r.get("file")?, version: r.get("version")?, size: r.get("size")?, time: r.get("time")?, who: r.get("who")? });
        Ok(self.list("SELECT * FROM firmware ORDER BY n DESC LIMIT 1", &[], one)?.pop())
    }

    pub fn has_firmware(&self, file: &str) -> Result<bool> {
        self.read(|db| db.query_row("SELECT EXISTS (SELECT 1 FROM firmware WHERE file = ?)", [file], |r| r.get(0)))
    }

    // ---- 账号 ----
    pub fn no_account(&self) -> Result<bool> {
        self.read(|db| db.query_row("SELECT NOT EXISTS (SELECT 1 FROM account)", [], |r| r.get(0)))
    }

    /// 仅在尚无账号时创建，并发请求只有一个成功
    pub fn first_account(&self, name: &str, password: &str) -> Result<bool> {
        let sql = "INSERT INTO account (name, password, role) SELECT ?, ?, 'owner' WHERE NOT EXISTS (SELECT 1 FROM account)";
        Ok(self.write(sql, params![name, password])? > 0)
    }

    pub fn add_account(&self, name: &str, password: &str, role: Role) -> Result<bool> {
        Ok(self.write("INSERT OR IGNORE INTO account (name, password, role) VALUES (?, ?, ?)", params![name, password, word(role)])? > 0)
    }

    /// 密码的 BCrypt 哈希与角色
    pub fn account(&self, name: &str) -> Result<Option<(String, Role)>> {
        Ok(self.list("SELECT password, role FROM account WHERE name = ?", params![name], |r| Ok((r.get(0)?, unword(r, "role")?)))?.pop())
    }

    pub fn members(&self) -> Result<Vec<Value>> {
        self.list("SELECT name, role, used FROM account ORDER BY rowid", &[], |r| {
            Ok(json!({"name": r.get::<_, String>(0)?, "role": r.get::<_, String>(1)?, "last": r.get::<_, Option<i64>>(2)?.map(stamp)}))
        })
    }

    /// 修改角色、修改密码或删除账号后，该账号的登录全部失效；keep 为需要保留的令牌
    fn change(&self, sql: &str, p: &[&dyn ToSql], name: &str, keep: &str) -> Result<bool> {
        let mut db = self.db();
        let tx = db.transaction()?;
        let done = tx.execute(sql, p)? > 0;
        if done {
            tx.execute("DELETE FROM login WHERE name = ? AND token <> ?", [name, keep])?;
        }
        tx.commit()?;
        Ok(done)
    }

    pub fn set_password(&self, name: &str, password: &str, keep: &str) -> Result<bool> {
        self.change("UPDATE account SET password = ? WHERE name = ?", params![password, name], name, keep)
    }

    /// 最后一名管理员的角色不可更改。检查与修改在同一条语句中完成，并发请求不会同时成功
    pub fn set_role(&self, name: &str, role: Role) -> Result<bool> {
        let sql = "UPDATE account SET role = ?1 WHERE name = ?2 AND (?1 = 'owner' OR role <> 'owner' OR (SELECT COUNT(*) FROM account WHERE role = 'owner') > 1)";
        self.change(sql, params![word(role), name], name, "")
    }

    /// 最后一名管理员不可删除
    pub fn drop_account(&self, name: &str) -> Result<bool> {
        let sql = "DELETE FROM account WHERE name = ? AND (role <> 'owner' OR (SELECT COUNT(*) FROM account WHERE role = 'owner') > 1)";
        self.change(sql, params![name], name, "")
    }

    /// 登记一次登录，并清除最近使用时间早于 old 的令牌。校验密码需数十毫秒，期间密码已修改或账号已删除时拒绝登录
    pub fn enter(&self, token: &str, name: &str, password: &str, now: i64, old: i64) -> Result<bool> {
        self.write("DELETE FROM login WHERE used < ?", params![old])?;
        self.write("UPDATE account SET used = ? WHERE name = ?", params![now, name])?;
        Ok(self.write("INSERT INTO login (token, name, used) SELECT ?, name, ? FROM account WHERE name = ? AND password = ?", params![token, now, name, password])? > 0)
    }

    /// 令牌对应的用户名、角色与最近使用时间
    pub fn login(&self, token: &str) -> Result<Option<(String, Role, i64)>> {
        self.read(|db| {
            db.prepare_cached("SELECT name, role, login.used FROM login JOIN account USING (name) WHERE token = ?")?
                .query_row([token], |r| Ok((r.get(0)?, unword(r, "role")?, r.get(2)?)))
                .optional()
        })
    }

    pub fn touch(&self, token: &str, name: &str, now: i64) -> Result<()> {
        self.write("UPDATE login SET used = ? WHERE token = ?", params![now, token])?;
        self.write("UPDATE account SET used = ? WHERE name = ?", params![now, name]).map(drop)
    }

    pub fn leave(&self, token: &str) -> Result<()> {
        self.write("DELETE FROM login WHERE token = ?", params![token]).map(drop)
    }
}

/// 执行尚未完成的升级步骤，每一步在一个事务中完成
pub fn upgrade(db: &mut Connection, steps: &[&str]) -> Result<(), Box<dyn Error>> {
    let at: i64 = db.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    if at as usize > steps.len() {
        return Err("数据库由更高版本的后端创建，请升级后端".into());
    }
    if at == 0 && db.query_row("SELECT EXISTS (SELECT 1 FROM sqlite_master)", [], |r| r.get(0))? {
        return Err("数据库格式过旧，请移走该文件后重新启动".into());
    }
    for (n, step) in (1i64..).zip(steps).skip(at as usize) {
        let tx = db.transaction()?;
        tx.execute_batch(step)?;
        tx.pragma_update(None, "user_version", n)?;
        tx.commit()?;
    }
    Ok(())
}

fn round(x: f64) -> f64 {
    (x * 1000.0).round() / 1000.0
}

/// 角色、报警类型等枚举在数据库中以文本保存，写法与 JSON 一致
fn word(x: impl Serialize) -> String {
    json!(x).as_str().unwrap_or_default().into()
}

fn unword<T: DeserializeOwned>(r: &Row, column: &str) -> Result<T> {
    serde_json::from_value(Value::String(r.get(column)?)).map_err(|e| rusqlite::Error::FromSqlConversionFailure(0, Type::Text, e.into()))
}

/// 数据库中的 JSON 内容。写入前均已校验；若无法解析则按空对象处理，避免单行损坏影响整页
fn content(r: &Row) -> Result<Value> {
    let v = serde_json::from_str(&r.get::<_, String>("content")?).unwrap_or_default();
    Ok(if matches!(v, Value::Object(_)) { v } else { json!({}) })
}

fn alarm(r: &Row) -> Result<Alarm> {
    let kind: Kind = unword(r, "kind")?;
    Ok(Alarm {
        id: r.get("id")?,
        house: r.get("house")?,
        kind,
        zone: r.get("zone")?,
        level: kind.level(),
        t: r.get("t")?,
        end: r.get("ended")?,
        worst: r.get("worst")?,
        limit: r.get("bound")?,
        seen: r.get("seen")?,
    })
}

fn command(r: &Row) -> Result<Value> {
    Ok(json!({
        "id": r.get::<_, i64>("id")?, "t": r.get::<_, Option<u32>>("t")?, "time": r.get::<_, String>("time")?, "who": r.get::<_, String>("who")?,
        "command": content(r)?, "ok": r.get::<_, Option<bool>>("ok")?, "why": r.get::<_, Option<String>>("why")?,
    }))
}
