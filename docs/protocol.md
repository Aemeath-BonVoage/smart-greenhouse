# 通信协议

系统由 5 个程序组成，相互之间仅通过本文规定的接口通信，任一程序均可独立替换。

```mermaid
flowchart LR
  P[大棚仿真<br>greenhouse/plant.py] <-- Modbus-RTU --> E[ESP32 控制器<br>firmware/]
  E <-- MQTT --> B((Mosquitto))
  C[小车仿真<br>greenhouse/plant.py] <-- MQTT --> B
  B <--> S[后端<br>server/]
  S <-- HTTP / WebSocket --> W[客户端<br>web/]
```

## 1 通用约定

- **时间 `t`**：自 1970 年 1 月 1 日 00:00 起的分钟数，采用大棚当地时间，整数。`t % 1440` 为当日第几分钟，`t / 1440` 取整为日序号。仿真从当天开始，速度可调，因此仿真时间可能超前于实际时间。仿真时，控制器由气象站寄存器获取时间；接入实际大棚时改用网络对时，见[固件说明](../firmware/README.md#接入实际大棚)。
- **时间回退**：实际大棚的时间不会回退，仅在仿真重新启动时出现。后端收到的 `online/sim` 为 1，且 `state` 的时间回退超过 60 min 时，删除该大棚在新时间之后的历史数据。非仿真大棚的数据不会因此删除。
- **棚号**：1～16 个小写字母、数字或 `-`，保存在控制器中，演示时为 `1`。
- **区号**：对外接口统一为 1～4，1 区靠近大门。
- **设备顺序**：`heat` 加热、`fan` 风机、`window` 侧窗、`co2` CO₂ 补给、`shade` 遮阳、`mist` 喷雾、`lamp` 补光、`drip` 滴灌。包含 8 个元素的数组均采用该顺序，开度为 0～1。
- **读数与真值**：控制器、后端和客户端仅使用传感器读数。真值仅由仿真程序提供，通过独立主题 `truth` 发布，用于仿真控制台的对比曲线。

## 2 Modbus-RTU：控制器与现场设备

使用 ESP32 串口 1，波特率 115200，8 个数据位，无校验，1 个停止位。仿真时，QEMU 将该串口映射到本机 TCP 端口 5020，由大棚仿真程序连接并模拟全部从站，帧格式和 CRC-16 校验与 RS485 总线一致。使用实物开发板时，仿真程序经 USB 转 TTL 模块连接该串口。

ESP32 为主站，每个仿真分钟读取 5 个从站，计算后写入 4 个分区的设备开度。单次请求超时 200 ms，最多重发 2 次。

**从站 1～4：分区**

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
| 04 读 | 2 | 太阳辐射 | 0.1 W/m² | 无符号 |
| 04 读 | 3、4 | 时间 `t` | 分钟 | 32 位无符号，高字在前 |

地址或数值无效时，从站返回标准异常码：01 不支持的功能码，02 无效的寄存器地址，03 数值超出范围。

## 3 MQTT：控制器、小车与后端

主题格式为 `greenhouse/棚号/…`，下文仅列出其后的部分。消息内容为 JSON，除注明外 QoS 为 1。

| 主题 | 方向 | 发送时机 |
|---|---|---|
| `state` | ESP32 → 后端 | 每分钟一条 |
| `past` | ESP32 → 后端 | 续传未能及时发送的 `state`，格式相同，仅存储，不作为当前状态 |
| `event` | ESP32 → 后端 | 事件发生时，断网期间保存并在恢复后续传 |
| `info` | ESP32 → 后端 | 连接时一条，保留消息 |
| `command` | 后端 → ESP32 | 用户下发指令时 |
| `car/goal` | ESP32 → 小车 | 派车时 |
| `car/result` | 小车 → ESP32 | 完成一次测量后 |
| `car/state` | 小车 → 后端 | 每秒约 5 条，QoS 0 |
| `truth` | 大棚仿真 → 后端 | 每分钟一条，仅仿真时提供 |
| `sim` | 后端 → 大棚仿真 | 仿真控制台调节速度或触发扰动时 |
| `online/esp32`、`online/car`、`online/sim` | 各程序 → 后端 | 上线时发送 `1`，掉线时由服务器代发 `0`（遗嘱消息），保留消息。ESP32 在线但持续 3 min 未上报状态时，后端判定为离线；仿真可以暂停，`online/sim` 为 `1` 时不作此判定。ESP32 同时订阅 `online/car`，小车离线时不派车。`online/sim` 另有取值 `2`，见下文 |

ESP32 将 `state`、`past` 和 `event` 先写入 Flash 再发送，收到服务器确认后标记完成，断网和掉电均不丢失数据。该机制可能产生重复消息：同一大棚同一分钟的 `state` 仅保留一条，时间与内容均相同的 `event` 仅保留一条。

**`online/sim` 为 `2`** 表示仿真程序正在回放历史数据，用于演示启动阶段。此时正常判断并记录报警，但不推送到群机器人；控制器尚未上线，不判为离线。回放结束后改为 `1`。

### 3.1 `state`

```json
{"t": 29970725, "set": {"T": 16.1, "RH": 84.0}, "plan": [[0, 16.1, 84]], "out": {"T": 3.2, "RH": 78.0, "G": 120},
 "zones": [{"T": 16.12, "RH": 83.7, "CO2": 812, "soil": 75.2,
            "RHfix": 84.9, "CO2fix": 790, "sd": 0.6, "light": 8.2, "doubt": 0, "lost": 0, "guard": 0,
            "u": [0.42, 0.10, 0, 0.2, 0, 0, 1, 0], "manual": 2, "left": [0, 30, 0, 0, 0, 0, 0, 0]}]}
```

- `plan`：设定计划，1～6 个时段，每个时段为 `[起始分钟, 温度, 湿度]`，按时间升序排列；首个时段之前沿用最后一个时段。`set` 为当前生效的设定值。
- `zones`：共 4 项。`RH`、`CO2` 为传感器读数，`RHfix`、`CO2fix` 为校正值，`sd` 为湿度偏差估计的标准差（%RH），`light` 为当日累计光照（mol/m²）。
- `doubt` 为 1 表示发生读数突变，或通信中断、控制器停机 3 min 以上后恢复，等待小车校准；`lost` 为 1 表示该分区通信中断；`guard` 为 1 表示安全保护生效。
- `manual`：按位表示手动控制的设备，第 0 位为加热。`left`：手动控制的剩余分钟数，0 表示自动控制或无限期手动。

### 3.2 `info`

```json
{"version": "1.0.1", "chip": "ESP32 v3.0", "ip": "10.0.2.15", "boot": "power"}
```

### 3.3 `event`

均包含 `t` 和 `type`：

| `type` | 其他字段 | 含义 |
|---|---|---|
| `doubt` | `zone`，`jump` | 模型残差突变 `jump` %RH，随后派小车校准 |
| `check` | `zone`，`rh`，`co2`，`before`，`after` | 现场校准完成：固定传感器比小车测量值高 `rh` %RH、`co2` ppm；湿度偏差估计由 `before` 更新为 `after` |
| `late` | `zone` | 小车 40 min 内未返回测量结果，15 min 后重新派车 |
| `lost`、`found` | `zone` | 连续 3 次读取失败；通信恢复，随后派小车校准。总线整体中断时，仅在恢复后上报 `found` |
| `boot` | `reason` | 控制器重启：`power` 上电或供电电压过低，`watchdog` 看门狗复位，`update` 升级后首次启动，`rollback` 版本回滚，`software` 其他 |
| `update` | `ok`，`version` 或 `why` | 升级成功，或失败原因 |
| `reply` | `id`，`ok`，`why` | 对指令的响应，未执行时给出原因 |

### 3.4 `command`

均包含 `id`（整数，由后端生成，用于匹配响应）和 `type`：

| `type` | 其他字段 | 含义 |
|---|---|---|
| `plan` | `plan` | 修改设定计划，格式同 `state`。温度范围 10～25 ℃，湿度范围 60～90 % |
| `device` | `zone`，`device`，`value`，`minutes` | 手动控制指定分区的设备。`value` 为 0～1，为 `null` 时立即恢复自动控制；`minutes` 为自动恢复前的分钟数（1～1440），省略时保持手动 |
| `auto` | 无 | 全部设备恢复自动控制 |
| `car` | `zone` | 派小车到指定分区校准 |
| `update` | `port`，`file`，`version` | 从后端下载指定固件并升级。后端与 MQTT 服务器位于同一主机，因此仅给出端口和文件名。响应仅表示是否接受指令，升级结果由 `update` 事件给出 |

### 3.5 小车

```json
car/goal    {"id": 12, "zone": 3, "t": 29970725}
car/result  {"id": 12, "zone": 3, "from": 29970728, "to": 29970730, "T": 16.2, "RH": 84.4, "CO2": 771}
car/state   {"t": 29970726.4, "x": 21.5, "v": 0.3, "state": "drive", "zone": 3, "id": 12}
```

- `goal` 中 `zone` 为 0 表示返回充电点。
- `result` 为 `from`～`to` 时段的测量平均值，控制器将其与固定传感器同一时段的平均值比较。
- `x`：小车与充电点的距离，m。`v`：速度，m/s，返回时为负。
- `state`：`dock` 充电，`drive` 前往测点，`wait` 避障等待，`align` 对准测点，`measure` 测量，`idle` 待命，`back` 返回充电点。

### 3.6 `truth`

```json
{"t": 29970725, "zones": [{"T": 16.08, "RH": 85.0, "CO2": 780, "soil": 75.0}]}
```

### 3.7 `sim`

仅由仿真控制台使用：

| `type` | 其他字段 | 含义 |
|---|---|---|
| `speed` | `value` | 仿真速度，仿真分钟/秒，0 为暂停，默认为 1 |
| `door` | `zone`，`minutes` | 侧门开启 |
| `splash` | `zone`，`minutes` | 地面洒水 |
| `jump` | `zone`，`value` | 湿度传感器在漂移的基础上偏差突变 `value` %RH，重复触发时不累加 |
| `swap` | `zone`，`minutes` | 更换湿度传感器，期间该分区通信中断；新传感器的偏差为 0.8 %RH，此后保持不变 |
| `mute` | `zone`，`minutes` | 分区从站停止响应，模拟通信中断 |

## 4 HTTP：后端与客户端

请求与响应均为 JSON，时间参数使用 `t`。出错时返回相应状态码和 `{"why": "原因"}`；请求内容过长返回 413，权限不足返回 403。

**身份验证**：客户端登录后获得令牌，后续请求携带 `Authorization: Bearer 令牌`，令牌 7 天未使用时失效。APP 与后端不同源，无法使用 Cookie，因此采用令牌方式。

**角色 `role`**：`owner` 管理员，`operator` 操作员，`viewer` 访客。未注明权限的接口对所有已登录用户开放。

### 4.1 账号

| 接口 | 说明 |
|---|---|
| `GET /api/health` | 无需登录。返回 `{"version": "1.1.0", "up": 秒数, "mqtt": true}`，APP 设置服务器地址时用于检测 |
| `GET /api/setup` | 无需登录。尚未创建账号时返回 `{"needed": true}` |
| `POST /api/setup` | 无需登录。创建管理员账号，内容 `{"name", "password"}`，返回值同登录。仅可调用一次，之后返回 409 |
| `POST /api/login` | 无需登录。内容 `{"name", "password"}`，返回 `{"token", "name", "role"}`。验证失败返回 401；连续失败 5 次后锁定 1 min，返回 429 |
| `POST /api/logout` | 注销令牌，返回 204 |
| `GET /api/me` | 返回 `{"name", "role"}`，令牌失效返回 401 |
| `POST /api/password` | 修改当前账号的密码，内容 `{"old", "new"}`，返回 204，同时注销其他设备的登录 |
| `GET /api/members` | 管理员。返回 `[{"name", "role", "last": 最近使用时间或 null}]` |
| `POST /api/members` | 管理员。添加成员，内容 `{"name", "password", "role"}`，返回 204，用户名重复返回 409 |
| `POST /api/members/用户名` | 管理员。修改角色或重置密码，内容 `{"role"}` 或 `{"password"}`，返回 204。最后一名管理员的角色不能修改 |
| `DELETE /api/members/用户名` | 管理员。删除成员，返回 204。不能删除当前账号 |

### 4.2 大棚

以下接口均可附加参数 `house=棚号`，省略时为第一个大棚。提示级报警（`bias`）恢复后视为已处理，不计入未处理的报警。

| 接口 | 说明 |
|---|---|
| `GET /api/houses` | 返回 `[{"id": "1", "name": "1 号大棚", "online": {…}, "state": 最新 state 或 null, "alarms": 未处理报警数}]`。新的控制器连接后自动加入列表 |
| `DELETE /api/houses/棚号` | 管理员。删除大棚及其全部数据，返回 204。控制器在线时返回 409，须先断开控制器电源 |
| `GET /api/state` | 返回 `{"state": 最新 state 或 null, "car": 最新 car/state 或 null, "online": {"esp32": true, "car": true, "sim": true}, "info": 最新 info 或 null, "alarms": [未恢复或未处理的报警]}` |
| `GET /api/history?zone=2&from=…&to=…` | 历史曲线，见 4.3 |
| `GET /api/days?from=…&to=…` | 日报，`from`、`to` 为日序号，最多 31 天，见 4.3 |
| `GET /api/export?from=…&to=…` | 导出 CSV，最多 31 天，每分钟每分区一行，依次为时间、区号、区名、温度、湿度及其读数、CO₂ 及其读数、土壤水分、当日累计光照、8 种设备的开度、室外温度、室外湿度、日照、设定温度、设定湿度 |
| `GET /api/events?before=…&limit=50` | 事件列表，新的在前。每条为 `event` 的内容加序号 `n`，`before` 为上一页最后一条的 `n`。不包含 `reply` |
| `GET /api/alarms?before=…&limit=50` | 报警列表，新的在前，格式见 4.3。报警、操作记录和农事记录的 `before` 均为上一页最后一条的 `id` |
| `POST /api/alarms/编号/seen`、`POST /api/alarms/seen` | 管理员、操作员。将单条或全部报警标为已处理，返回 204 |
| `GET /api/settings`、`POST /api/settings` | 大棚资料与报警设置，见 4.3。仅管理员可修改，提交需要修改的项，返回完整设置 |
| `GET /api/notes?before=…&limit=50` | 农事记录，新的在前：`[{"id", "t", "zone", "kind", "text", "who"}]`。`zone` 为 0 表示整棚；`kind`：`water` 灌溉，`feed` 施肥，`spray` 施药，`plant` 定植，`harvest` 采收，`other` 其他 |
| `POST /api/notes`、`DELETE /api/notes/编号` | 管理员、操作员。添加记录，内容 `{"zone", "kind", "text", "t"}`，返回该记录；删除记录，操作员仅能删除本人的记录 |
| `POST /api/notify/test` | 管理员。向已配置的群机器人发送测试消息，返回 `{"ok": true, "why": null}`，失败时给出原因 |
| `POST /api/commands` | 管理员、操作员；`update` 仅限管理员。内容同 `command`，不含 `id`；升级时仅提交 `{"type": "update"}`，由后端补充固件信息。返回 `{"id": 17}`；控制器离线时返回 503。控制器 10 s 内未响应时记为失败 |
| `GET /api/commands?before=…&limit=50` | 操作记录，新的在前，格式见 4.3 |
| `GET /api/firmware` | 服务器上的最新固件：`{"version", "size", "time", "who"}`，没有时为 `null` |
| `POST /api/firmware` | 管理员。上传固件，内容为 `greenhouse.bin`，返回值同上。非本项目固件返回 400 |
| `GET /firmware/文件名` | 无需登录，供 ESP32 下载。文件名包含随机字符串 |
| `POST /api/sim` | 管理员、操作员。仿真控制台使用，内容同 `sim`，返回 204；仿真程序离线时返回 503 |

### 4.3 数据格式

**历史曲线**：按列返回，各列等长，缺失数据为 `null`。数据点超过 1500 个时，按时间合并并取平均：

```json
{"t": [0, 1], "T": [], "RH": [], "CO2": [], "soil": [], "RHfix": [], "CO2fix": [], "u": [[], [], [], [], [], [], [], []],
 "out": {"T": [], "RH": [], "G": []}, "set": {"T": [], "RH": []}, "truth": {"T": [], "RH": [], "CO2": [], "soil": []}}
```

**日报**：每天一项，不包含无数据的日期。`minutes` 为有效数据的分钟数；`T`、`RH`、`CO2` 为最低、平均、最高值，湿度和 CO₂ 使用校正值；`wet` 为湿度超过报警阈值的分钟数；`light` 为光照，mol/m²；`hours` 为 8 种设备折合全开的小时数，乘以额定值和面积得到用电、用水和 CO₂ 用量。`minutes` 为 0 时，`T`、`RH`、`CO2` 为 `null`：

```json
[{"day": 20812, "zones": [{"minutes": 1440, "T": [15.9, 17.2, 24.1], "RH": [70.1, 82.3, 86.0], "CO2": [398, 640, 1000], "wet": 12, "light": 14.8,
  "hours": [6.1, 4.0, 0, 2.2, 0, 0, 7.5, 0.4]}]}]
```

**报警**：`end` 为恢复时间，未恢复时为 `null`；`worst` 为报警期间的极值，偏差报警取绝对值，`lost`、`guard`、`offline` 无此值；`seen` 为处理人，未处理时为 `null`；`zone` 为 0 表示整棚；`level`：2 紧急，1 一般，0 提示：

```json
{"id": 5, "house": "1", "kind": "wet", "zone": 2, "level": 1, "t": 29970725, "end": null, "worst": 93.1, "limit": 90, "seen": null}
```

**操作记录**：`ok` 为 `null` 表示尚未响应：

```json
{"id": 17, "t": 29970725, "time": "2026-12-24T08:00:00+08:00", "who": "用户名", "command": {"type": "auto"}, "ok": true, "why": null}
```

以下操作不经过控制器，同样写入操作记录，`command` 的内容分别为：

| 操作 | `command` |
|---|---|
| 修改设置 | `{"type": "settings", 修改的项}`，不包含群机器人地址 |
| 成员管理 | `{"type": "member", "do": "add"、"role"、"password" 或 "remove", "name", "role"}` |
| 上传固件 | `{"type": "firmware", "version", "size"}` |
| 删除大棚 | `{"type": "house", "do": "remove", "id", "name"}` |

**设置**：`area` 为面积，m²；`rated` 为单位面积额定值，加热和补光为 W/m²，CO₂ 补给为 g/(h·m²)，滴灌和喷雾为 L/(h·m²)；`notify.to` 为推送平台：`none` 关闭，`wecom` 企业微信，`dingtalk` 钉钉，`feishu` 飞书。`notify` 仅对管理员返回。群机器人不推送“提示”级报警；机器人的安全设置应选择“自定义关键词”，并填写大棚名称：

```json
{"name": "1 号大棚", "area": 384, "zones": [{"name": "1 区", "crop": "生菜", "since": "2026-12-01"}],
 "rated": {"heat": 220, "lamp": 60, "co2": 10.8, "drip": 3, "mist": 0.25},
 "alarms": {"cold": {"on": true, "limit": 10, "minutes": 10}, "hot": {"on": true, "limit": 33, "minutes": 10}, "wet": {"on": true, "limit": 90, "minutes": 30},
            "co2": {"on": true, "limit": 1500, "minutes": 10}, "dry": {"on": true, "limit": 60, "minutes": 30}, "bias": {"on": true, "limit": 5, "minutes": 0},
            "lost": {"on": true}, "guard": {"on": true}, "offline": {"on": true, "minutes": 1}},
 "notify": {"to": "none", "url": ""}}
```

修改设置时仅提交需要修改的项，后端逐层合并；修改 `zones` 时须提交 4 项，未修改的项为 `{}`。取值范围：名称 1～20 个字符，面积 1～1000000 m²，额定值 0～10000，`minutes` 0～1440（离线报警不小于 1），阈值 `limit` 如下：

| `cold` | `hot` | `wet` | `co2` | `dry` | `bias` |
|---|---|---|---|---|---|
| −10～25 ℃ | 15～60 ℃ | 40～100 % | 500～10000 ppm | 0～98 % | 1.5～20 %RH |

## 5 WebSocket：实时推送

地址为 `/ws/state`。连接后客户端首先发送 `{"token": "令牌", "house": "1"}`，验证通过后服务器返回 `{"topic": "hello"}`，否则以状态码 4401 关闭连接。切换大棚时发送 `{"house": "2"}`。推送消息的格式为 `{"topic": …, "house": "1", "data": …}`，除报警外仅推送当前大棚：

| `topic` | `data` |
|---|---|
| `state`、`car`、`truth`、`info` | 同 MQTT 的 `state`、`car/state`、`truth`、`info` |
| `event` | 同 `/api/events` 中的一条，包含 `n` |
| `alarm` | 同 `/api/alarms` 中的一条，触发、恢复和标为已处理时各推送一次，推送所有大棚 |
| `command` | 同 `/api/commands` 中的一条，下发和收到响应时各推送一次 |
| `online` | `{"esp32": true, "car": true, "sim": true}` |
| `settings` | 设置发生变更，内容同 `/api/settings`，不包含 `notify` |

## 6 演示数据

`web/public/demo.json` 为演示模式使用的仿真录像，由 `greenhouse/record.py` 生成。其中温室为仿真对象，控制采用与 ESP32 固件相同的 C 代码，报警由后端程序判断。各分区的湿度和 CO₂ 传感器均有缓慢漂移。

- `t` 为首条数据的时间，`play` 为开始播放的时间，此前的数据作为历史。各列均为每分钟一个数值，播放时将日期平移到当天。
- `plan`、`out`、`zones`、`truth`、`events`、`alarms`、`settings`、`info` 的内容与前文一致，其中逐分钟数据按列存储，整列相同时仅存一个数值。`zones[z].u` 为 8 列。
- `acts` 为录制时触发的扰动：`{"type", "zone", "from", "to", "value"}`，`type` 同 `sim`，`from`、`to` 为起止时间。
- `car` 的每条记录为 `[t, x, v, state, zone, id]`，仅在小车移动时密集记录，中间位置按时间插值，停止时保持不变。

## 7 端口

默认仅监听本机。需要局域网访问时，后端使用参数 `--address 0.0.0.0`（`python demo.py --phone` 和 `--board` 已包含该参数）；使用 `--board` 时 Mosquitto 同样监听局域网，并启用密码认证。

| 端口 | 用途 |
|---|---|
| 5020 | QEMU 串口 1 |
| 1883 | Mosquitto |
| 8080 | 后端，同时提供网页端访问 |
| 5173 | 网页端开发服务器 |
