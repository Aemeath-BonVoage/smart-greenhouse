-- 数据库结构第 1 版。后续变更须在 store.rs 的 STEPS 末尾追加升级步骤，不得修改本文件中的表结构，已有数据库均按此建立。
-- t 为自 1970 年起的分钟数，采用大棚当地时间

CREATE TABLE house (
    n INTEGER PRIMARY KEY,                        -- 接入顺序
    id TEXT NOT NULL UNIQUE,                      -- 棚号
    settings TEXT NOT NULL,                       -- 大棚资料、报警设置、群机器人地址
    state TEXT,                                   -- 最近一条 state 的原文
    info TEXT
);

CREATE TABLE minute (                             -- 每分钟一行：室外气象与设定值
    house TEXT NOT NULL,
    t INTEGER NOT NULL,
    out_temp REAL, out_rh REAL, out_sun REAL,
    set_temp REAL, set_rh REAL,
    PRIMARY KEY (house, t)
) WITHOUT ROWID;

CREATE TABLE zone_minute (                        -- 每分区每分钟一行：读数、校正值、8 种设备的开度，以及仿真提供的真值
    house TEXT NOT NULL,
    zone INTEGER NOT NULL,
    t INTEGER NOT NULL,
    temp REAL, rh REAL, co2 REAL, soil REAL, rh_fix REAL, co2_fix REAL, -- 通信中断期间为空
    light REAL,                                   -- 当日累计光照，mol/m²
    heat REAL, fan REAL, side_window REAL, gas REAL, shade REAL, mist REAL, lamp REAL, drip REAL,
    true_temp REAL, true_rh REAL, true_co2 REAL, true_soil REAL,
    PRIMARY KEY (house, zone, t)
) WITHOUT ROWID;

CREATE TABLE event (                              -- 现场校准、通信中断、重启、升级等事件
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    house TEXT NOT NULL,
    t INTEGER NOT NULL,
    content TEXT NOT NULL,
    UNIQUE (house, t, content)                    -- 控制器未收到确认时会重发，以此去重
);
CREATE INDEX event_page ON event (house, n);

CREATE TABLE alarm (                              -- 每条报警从触发到恢复对应一行
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    house TEXT NOT NULL,
    kind TEXT NOT NULL,
    zone INTEGER NOT NULL,                        -- 0 表示整棚
    t INTEGER NOT NULL,
    ended INTEGER,                                -- 恢复时间，未恢复时为空
    worst REAL,
    bound REAL,                                   -- 判定所用的阈值
    seen TEXT                                     -- 处理人
);
CREATE INDEX alarm_page ON alarm (house, id);

CREATE TABLE command (                            -- 操作记录：操作人、时间、内容与控制器的响应
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    house TEXT NOT NULL,                          -- 与具体大棚无关的操作（如添加成员）为空
    t INTEGER,
    time TEXT NOT NULL,
    who TEXT NOT NULL,
    content TEXT NOT NULL,
    ok INTEGER,                                   -- 尚未响应时为空
    why TEXT
);

CREATE TABLE note (                               -- 农事记录
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    house TEXT NOT NULL,
    t INTEGER NOT NULL,
    zone INTEGER NOT NULL,                        -- 0 表示整棚
    kind TEXT NOT NULL,
    text TEXT,                                    -- 为空表示已删除；保留该行，使以其为起点的分页查询仍有效
    who TEXT NOT NULL
);
CREATE INDEX note_page ON note (house, t, id);

CREATE TABLE firmware (
    n INTEGER PRIMARY KEY AUTOINCREMENT,
    file TEXT NOT NULL UNIQUE,
    version TEXT NOT NULL,
    size INTEGER NOT NULL,
    time TEXT NOT NULL,
    who TEXT NOT NULL
);

CREATE TABLE account (
    name TEXT PRIMARY KEY,
    password TEXT NOT NULL,                       -- BCrypt 哈希，不保存明文
    role TEXT NOT NULL,
    used INTEGER                                  -- 最近使用时间，Unix 时间，s
);

CREATE TABLE login (                              -- 登录令牌，仅保存 SHA-256
    token TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    used INTEGER NOT NULL
);
