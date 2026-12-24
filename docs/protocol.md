# 各部分之间怎么通信

整套系统有五个程序，彼此只通过下面的接口打交道，换掉任何一个都不影响其他的。

```mermaid
flowchart LR
  P[大棚仿真<br>greenhouse/plant.py] <-- Modbus-RTU --> E[ESP32 控制器<br>firmware/]
  E <-- MQTT --> B((Mosquitto))
  C[小车仿真<br>greenhouse/plant.py] <-- MQTT --> B
  B <--> S[后端<br>server/]
  S <-- HTTP / WebSocket --> W[网页<br>web/]
```

## 约定

- **时间 `t`**：从 1970 年 1 月 1 日 0 点起的分钟数，按大棚当地时间，整数。`t % 1440` 是当天第几分钟，`t / 1440` 取整是第几天，都能直接换成日期。仿真从“今天”开始走，快慢可以调，所以它走在真实时间前面。
- **时间往回跳**：真的大棚不会。仿真重新开始时会，后端看到 `online/sim` 是 1、`state` 的时间又往回跳了 60 分钟以上，就把这个棚在新时间之后的旧数据删掉。不是仿真的棚永远不自动删数据。
- **棚号**：1～16 个小写字母、数字或 `-`，写在控制器里。演示时是 `1`。
- **区号**：对外一律 1～4，1 区靠门。
- **设备顺序**：`heat` 加热、`fan` 风机、`window` 侧窗、`co2` 补 CO₂、`shade` 遮阳、`mist` 喷雾、`lamp` 补光、`drip` 滴灌。凡是 8 个数的数组都按这个顺序，开度 0～1。
- **读数和真值分开**：控制器、后端和网页只看得到读数。真值只有大棚仿真知道，单独走 `truth`，只给演示台画对比图。

## Modbus-RTU：控制器 ↔ 大棚

ESP32 的串口 1，115200 波特，8 个数据位、无校验、1 个停止位。仿真时 QEMU 把这个串口接到本机 TCP 5020 端口，大棚仿真连上去，扮演全部从站。帧格式和 CRC16 与真实 RS485 总线一样。

ESP32 是主站。每个仿真分钟读一遍 5 个从站，算完再把 4 个区的开度写回去。一次请求等 200 ms，没有回应就重发，最多 2 次。

**从站 1～4：四个区**

| 功能码 | 寄存器 | 内容 | 单位 | 类型 |
|---|---|---|---|---|
| 04 读 | 0 | 温度 | 0.01 ℃ | 有符号 |
| 04 读 | 1 | 湿度 | 0.01 %RH | 无符号 |
| 04 读 | 2 | CO₂ | 0.1 ppm | 无符号 |
| 04 读 | 3 | 土壤水分 | 0.01 % | 无符号 |
| 10 写、03 读 | 0～7 | 8 种设备的开度 | 0.01 % | 无符号，0～10000 |

**从站 5：室外气象站**

| 功能码 | 寄存器 | 内容 | 单位 | 类型 |
|---|---|---|---|---|
| 04 读 | 0 | 温度 | 0.01 ℃ | 有符号 |
| 04 读 | 1 | 湿度 | 0.01 %RH | 无符号 |
| 04 读 | 2 | 日照 | 0.1 W/m² | 无符号 |
| 04 读 | 3、4 | 时间 `t` | 分钟 | 32 位无符号，高字在前 |

地址或数值不对时，从站回标准的异常码：01 功能码不支持，02 寄存器地址不对，03 数值超出范围。

## MQTT：控制器、小车、后端

主题都是 `greenhouse/棚号/…`，下面只写后面的部分。内容都是 JSON，QoS 1。

| 主题 | 谁发 → 谁收 | 什么时候发 |
|---|---|---|
| `state` | ESP32 → 后端 | 每分钟一条 |
| `past` | ESP32 → 后端 | 当时没发成的 `state`，接上以后补发，内容一样，只存起来，不当作现在的情况 |
| `event` | ESP32 → 后端 | 有事才发，断网时先存着，接上以后补发 |
| `info` | ESP32 → 后端 | 连上时一条，保留消息 |
| `command` | 后端 → ESP32 | 有人操作时 |
| `car/goal` | ESP32 → 小车 | 派车时 |
| `car/result` | 小车 → ESP32 | 测完一次 |
| `car/state` | 小车 → 后端 | 每秒约 5 条，QoS 0 |
| `truth` | 大棚仿真 → 后端 | 每分钟一条，只有仿真才有 |
| `sim` | 后端 → 大棚仿真 | 演示台用：调快慢，模拟开门、洒水、读偏、断线 |
| `online/esp32`、`online/car`、`online/sim` | 各自 → 后端 | 上线发 `1`，掉线由服务器代发 `0`，保留消息。ESP32 也看 `online/car`，小车不在线就不派 |

`state`、`past` 和 `event`，ESP32 都是先写进自己的 Flash，再发出去，服务器确认收到了才算完，所以断网、断电都不丢。代价是偶尔会重复：同一个棚同一分钟的 `state` 只留一份，时间和内容都一样的 `event` 只留一条。

**`state`**

```json
{"t": 29970725, "set": {"T": 16.1, "RH": 84.0}, "plan": [[0, 16.1, 84]], "out": {"T": 3.2, "RH": 78.0, "G": 120},
 "zones": [{"T": 16.12, "RH": 83.7, "CO2": 812, "soil": 75.2,
            "RHfix": 84.9, "CO2fix": 790, "sd": 0.6, "light": 8.2, "doubt": 0, "lost": 0, "guard": 0,
            "u": [0.42, 0.10, 0, 0.2, 0, 0, 1, 0], "manual": 2, "left": [0, 30, 0, 0, 0, 0, 0, 0]}]}
```

- `plan` 是设定计划，1～6 段，每段是 `[从当天第几分钟起, 温度, 湿度]`，按时间排好；第一段之前，用最后一段的。`set` 是这会儿生效的那一段。
- `zones` 有 4 项。`RH`、`CO2` 是传感器读数，`RHfix`、`CO2fix` 是修正以后的值，`sd` 是湿度读偏还有多没把握（标准差，%RH），`light` 是今天累计的光照，mol/m²。
- `doubt` 为 1 表示读数突然变了，等小车去核实；`lost` 为 1 表示读不到这个区；`guard` 为 1 表示控制器正在强制保护。
- `manual` 按位表示哪些设备是手动的，第 0 位是加热；`left` 是手动的还剩几分钟自动交还，0 表示自动，或者一直手动。

**`info`**

```json
{"version": "1.1.0", "chip": "ESP32 v3.0", "ip": "10.0.2.15", "boot": "power"}
```

**`event`**，都带 `t` 和 `type`：

| `type` | 其他内容 | 意思 |
|---|---|---|
| `doubt` | `zone`，`jump` | 读数和模型的差突然变了 `jump` %RH，派车去看 |
| `check` | `zone`，`rh`，`co2`，`before`，`after` | 小车核对完：固定传感器比小车多读 `rh` %RH、`co2` ppm；湿度读偏的估计从 `before` 改成 `after` |
| `late` | `zone` | 派去这个区的小车 40 分钟没有结果，过一刻钟再派 |
| `lost`、`found` | `zone` | 连续 3 次读不到这个区；又读到了 |
| `boot` | `reason` | 控制器重启：`power` 上电，`watchdog` 看门狗，`update` 升级后第一次开机，`rollback` 新版不行、退回旧版，`software` 其他 |
| `update` | `ok`，`version` 或 `why` | 升级成功；或者没成功的原因 |
| `reply` | `id`，`ok`，`why` | 对一条指令的答复，没执行时写明原因 |

**`command`**，都带 `id`（整数，后端生成，用来对上答复）和 `type`：

| `type` | 其他内容 | 意思 |
|---|---|---|
| `plan` | `plan` | 改设定计划，格式同 `state` 里的。温度限 10～25 ℃，湿度限 60～90 % |
| `device` | `zone`，`device`，`value`，`minutes` | 手动开某个区的一种设备，`value` 是 0～1；`minutes` 是多少分钟后自动交还（1～1440），不写就一直手动；`value` 为 `null` 表示现在就交还自动 |
| `auto` | 无 | 全部设备交还自动 |
| `car` | `zone` | 派小车去这个区核对 |
| `update` | `port`，`file`，`version` | 从后端下载这个固件并升级。后端和 MQTT 服务器在同一台机器上，所以只给端口和文件名 |

**小车**

```json
car/goal    {"id": 12, "zone": 3, "t": 29970725}
car/result  {"id": 12, "zone": 3, "from": 29970728, "to": 29970730, "T": 16.2, "RH": 84.4, "CO2": 771}
car/state   {"t": 29970726.4, "x": 21.5, "v": 0.3, "state": "drive", "zone": 3, "id": 12}
```

- `goal` 里 `zone` 为 0 表示回充电点。
- `result` 是在 `from`～`to` 这几分钟里测的平均值。控制器拿固定传感器同一段时间的平均值和它比。
- `x` 是小车离充电点的距离，单位 m。`state`：`dock` 在充电，`drive` 去测点的路上，`wait` 前面有障碍，`align` 到了测点在对准，`measure` 正在测，`idle` 测完等任务，`back` 回充电点。
- `v` 是速度，单位 m/s，往回走是负的。

**`truth`**

```json
{"t": 29970725, "zones": [{"T": 16.08, "RH": 85.0, "CO2": 780, "soil": 75.0}]}
```

**`sim`**，只有演示台用：

| `type` | 其他内容 | 意思 |
|---|---|---|
| `speed` | `value` | 1 秒走几个仿真分钟，0 是暂停，1 是默认 |
| `door` | `zone`，`minutes` | 有人开门 |
| `splash` | `zone`，`minutes` | 有人洒水 |
| `jump` | `zone`，`value` | 湿度传感器突然读偏 `value` %RH |
| `mute` | `zone`，`minutes` | 这个区的从站不回应，模拟断线 |

## HTTP：后端 ↔ 网页和手机 APP

内容都是 JSON。时间参数都用 `t`。出错时返回对应的状态码和 `{"why": "原因"}`，内容太长返回 413，权限不够返回 403。

**登录用令牌，不用 cookie**：手机 APP 和后端不同源，cookie 带不过去。登录后拿到令牌，以后每次请求带上 `Authorization: Bearer 令牌`，7 天不用就失效。

身份 `role`：`owner` 管理员，`operator` 操作员，`viewer` 只看。下面“谁能用”没写的，登录了都能用。

**账号**

| 接口 | 用途 |
|---|---|
| `GET /api/health` | 不用登录。`{"version": "1.0.0", "up": 秒数, "mqtt": true}`，APP 填后端地址时先用它试一下 |
| `GET /api/setup` | 不用登录。还没有账号时返回 `{"needed": true}` |
| `POST /api/setup` | 不用登录。建第一个账号，是管理员，内容 `{"name", "password"}`，返回同登录。只能用一次，以后返回 409 |
| `POST /api/login` | 不用登录。内容 `{"name", "password"}`，返回 `{"token", "name", "role"}`。不对返回 401，连错 5 次锁 1 分钟，返回 429 |
| `POST /api/logout` | 令牌作废，返回 204 |
| `GET /api/me` | `{"name", "role"}`，令牌失效返回 401 |
| `POST /api/password` | 改自己的密码，内容 `{"old", "new"}`，返回 204。别处登录的都退出 |
| `GET /api/members` | 管理员。`[{"name", "role", "last": 上次用的时间或 null}]` |
| `POST /api/members` | 管理员。加人，内容 `{"name", "password", "role"}`，返回 204，重名返回 409 |
| `POST /api/members/名字` | 管理员。改身份或重设密码，内容 `{"role"}` 或 `{"password"}`，返回 204。最后一个管理员不能改成别的 |
| `DELETE /api/members/名字` | 管理员。删掉，返回 204。不能删自己 |

**大棚**。下面的都可以带 `house=棚号`，不带就是第一个棚。

| 接口 | 返回 |
|---|---|
| `GET /api/houses` | `[{"id": "1", "name": "1 号大棚", "online": {…}, "state": 最新一条或 null, "alarms": 没处理的报警有几条}]`。新的控制器一连上就会出现在这里 |
| `GET /api/state` | `{"state": 最新一条 state 或 null, "car": 最新一条 car/state 或 null, "online": {"esp32": true, "car": true, "sim": true}, "info": 最新一条 info 或 null, "alarms": [还没恢复或者没处理的报警]}` |
| `GET /api/history?zone=2&from=…&to=…` | 见下 |
| `GET /api/days?from=…&to=…` | 日报。`from`、`to` 是第几天（`t / 1440` 取整），最多 31 天，见下 |
| `GET /api/export?from=…&to=…` | 一个 CSV 文件，每分钟每区一行，最多 31 天 |
| `GET /api/events?before=…&limit=50` | 新的在前。每条是 `event` 的内容加一个流水号 `n`；`before` 填上一页最后一条的 `n`。`reply` 不在这里 |
| `GET /api/alarms?before=…&limit=50` | 报警记录，新的在前，格式见下 |
| `POST /api/alarms/编号/seen`、`POST /api/alarms/seen` | 管理员、操作员。一条或者全部标成处理了，返回 204 |
| `GET /api/settings`、`POST /api/settings` | 大棚资料和报警设置，见下。管理员才能改，只发要改的那几项，返回改完的 |
| `GET /api/notes?before=…&limit=50` | 农事记录，新的在前：`[{"id", "t", "zone", "kind", "text", "who"}]`。`zone` 为 0 是整个棚；`kind`：`water` 浇水，`feed` 施肥，`spray` 打药，`plant` 定植，`harvest` 采收，`other` 其他 |
| `POST /api/notify/test` | 管理员。往现在设置的群里发一条测试消息，返回 `{"ok": true, "why": null}`，没发成时写明原因 |
| `POST /api/notes`、`DELETE /api/notes/编号` | 管理员、操作员。记一条，内容 `{"zone", "kind", "text", "t"}`，返回这一条；删一条，自己记的才能删，管理员都能删 |
| `POST /api/commands` | 管理员、操作员；`update` 只有管理员。内容同 `command`，不带 `id`；升级时只写 `{"type": "update"}`，后端会补上文件。返回 `{"id": 17}`；控制器不在线时返回 503。控制器 10 秒没有答复，记成没成功 |
| `GET /api/commands?before=…&limit=50` | 操作记录，新的在前：`[{"id": 17, "t": 29970725, "time": "2026-12-24T08:00:00+08:00", "who": "名字", "command": {…}, "ok": true, "why": null}]`，还没答复时 `ok` 是 `null`。改设置、改成员也记在这里，`type` 是 `settings`、`member`、`firmware` |
| `GET /api/firmware` | 后端里存着的最新固件：`{"version", "size", "time", "who"}`，没有就是 `null` |
| `POST /api/firmware` | 管理员。上传固件，内容就是 `greenhouse.bin`，返回同上。不是这个项目的固件返回 400 |
| `GET /firmware/文件名` | 不用登录，给 ESP32 下载用。文件名里带一串随机的字母和数字，猜不到 |
| `POST /api/sim` | 管理员、操作员。演示台用，内容同 `sim`，返回 204；仿真不在线时返回 503 |

`/api/history` 按列返回，几列一样长，没有数据的地方是 `null`。超过 1500 个点就按时间合并取平均：

```json
{"t": [0, 1], "T": [], "RH": [], "CO2": [], "soil": [], "RHfix": [], "CO2fix": [], "u": [[], [], [], [], [], [], [], []],
 "out": {"T": [], "RH": [], "G": []}, "set": {"T": [], "RH": []}, "truth": {"T": [], "RH": [], "CO2": [], "soil": []}}
```

`/api/days` 一天一项。`minutes` 是有多少分钟的数据；`T`、`RH`、`CO2` 是最低、平均、最高，湿度和 CO₂ 用修正以后的；`wet` 是湿度超过报警门槛的分钟数；`light` 是光照 mol/m²；`hours` 是 8 种设备折合全开多少小时，乘上额定值和面积就是用电、用水、用气：

```json
[{"day": 20812, "zones": [{"minutes": 1440, "T": [15.9, 17.2, 24.1], "RH": [70.1, 82.3, 86.0], "CO2": [398, 640, 1000], "wet": 12, "light": 14.8,
  "hours": [6.1, 4.0, 0, 2.2, 0, 0, 7.5, 0.4]}]}]
```

报警。`end` 是恢复的时间，还没恢复是 `null`；`worst` 是最严重时的数，`lost`、`guard`、`offline` 没有；`seen` 是谁标的处理了，还没有就是 `null`；`zone` 为 0 是整个棚；`level`：2 急，1 一般，0 提醒：

```json
{"id": 5, "house": "1", "kind": "wet", "zone": 2, "level": 1, "t": 29970725, "end": null, "worst": 93.1, "limit": 90, "seen": null}
```

设置。`area` 是面积 m²；`rated` 是每平方米的额定值：加热、补光 W，补 CO₂ g/h，滴灌、喷雾 L/h；`notify.to`：`none`、`wecom` 企业微信、`dingtalk` 钉钉、`feishu` 飞书。`notify` 只给管理员看：

```json
{"name": "1 号大棚", "area": 384, "zones": [{"name": "1 区", "crop": "生菜", "since": "2026-12-01"}],
 "rated": {"heat": 220, "lamp": 60, "co2": 10.8, "drip": 3, "mist": 0.25},
 "alarms": {"cold": {"on": true, "limit": 10, "minutes": 10}, "hot": {"on": true, "limit": 33, "minutes": 10}, "wet": {"on": true, "limit": 90, "minutes": 30},
            "co2": {"on": true, "limit": 1500, "minutes": 10}, "dry": {"on": true, "limit": 60, "minutes": 30}, "bias": {"on": true, "limit": 5, "minutes": 0},
            "lost": {"on": true}, "guard": {"on": true}, "offline": {"on": true, "minutes": 1}},
 "notify": {"to": "none", "url": ""}}
```

**实时推送 `WebSocket /ws/state`**：连上以后先发一条 `{"token": "令牌", "house": "1"}`，通过了服务器回 `{"topic": "hello"}`，否则用 4401 关闭。要换一个棚，再发一条 `{"house": "2"}`。之后每条是 `{"topic": …, "house": "1", "data": …}`，除了报警，只推选中的那个棚：

| `topic` | `data` |
|---|---|
| `state`、`car`、`truth`、`info` | 同 MQTT 的 `state`、`car/state`、`truth`、`info` |
| `event` | 同 `/api/events` 的一条，带 `n` |
| `alarm` | 同 `/api/alarms` 的一条，开始、恢复、标处理时各推一次。所有的棚都推 |
| `command` | 同 `/api/commands` 的一条，新发出和得到答复时各推一次 |
| `online` | `{"esp32": true, "car": true, "sim": true}` |
| `settings` | 设置改了，同 `/api/settings`，没有 `notify` |

## 演示数据

`web/public/demo.json`：一段录下来的数据，没有后端时网页放它。由 `greenhouse/record.py` 生成，大棚是仿真的，控制用的是烧进 ESP32 的同一份 C 代码，报警是真的后端判断的。

- `t` 是第一条的时间，`play` 是从什么时候开始放，再往前的当作历史。所有的列都是每分钟一个数。放的时候把日期挪到“今天”。
- `plan`、`out`、`zones`、`truth`、`events`、`alarms`、`settings`、`info` 的内容同上面的，只是每分钟的数按列存，整列都一样的只写一个数。`zones[z].u` 是 8 列。
- `acts` 是录的时候安排的几件事：`{"type", "zone", "from", "to", "value"}`，`type` 同 `sim`，`from`、`to` 是起止时间。
- `car` 每条是 `[t, x, v, state, zone, id]`，只在小车动的时候密一些，中间的按时间插值，停着的时候保持不变。

## 端口

都只在本机监听。

| 端口 | 谁在用 |
|---|---|
| 5020 | QEMU 的串口 1 |
| 1883 | Mosquitto |
| 8080 | 后端，也提供打包好的网页 |
| 5173 | 开发网页时的 Vite |
