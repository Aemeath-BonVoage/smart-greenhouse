# ESP32 固件

控制器固件采用 C 语言编写，基于 ESP-IDF 5.5.7 和 FreeRTOS，在乐鑫提供的 QEMU 仿真器中运行，尚未在实物硬件上测试。

## 任务划分

| 任务 | 优先级 | 核心 | 功能 |
|---|---|---|---|
| `bus` 总线 | 8 | 1 | Modbus-RTU 主站：读取 4 个分区和气象站，写入 8 种设备的开度 |
| `check` 校准 | 7 | 1 | 状态估计、突变检测、小车调度，更新测量偏差与模型系数 |
| `control` 控制 | 6 | 1 | 执行指令，按校正值计算设备开度 |
| `net` 通信 | 2 | 0 | MQTT 上报与指令接收，自动重连 |

任务之间仅通过队列传递数据，不共享变量。通信任务运行在另一个核心且优先级最低，网络延迟不影响控制周期。

## 异常处理

| 异常 | 处理方式 | 代码 |
|---|---|---|
| 网络中断 | 本地控制不受影响。每分钟的状态和事件先写入 Flash 再发送，收到服务器确认后标记完成；网络恢复后先上报当前状态，再补传历史数据，最多保存约 2.2 天 | [`main/log.c`](main/log.c) |
| 掉电 | 设定计划与手动控制状态在变更时保存，偏差估计与模型系数在每次校准后及每小时保存，上电后恢复；未发送的数据不丢失 | [`main/store.c`](main/store.c) |
| 任务阻塞 | 看门狗在 10 s 后复位芯片 | `sdkconfig.defaults` |
| 升级失败 | 新固件写入备用分区，校验通过后切换。新固件在 5 min 内未连接服务器、未完成控制，或中途异常复位时，自动回滚到原版本 | [`main/update.c`](main/update.c) |
| 传感器通信中断 | 连续 3 次读取失败时上报，该分区设备保持原开度 | [`main/bus.c`](main/bus.c) |
| 传感器读数无效 | 丢弃超出量程的读数。设备先保持原开度，30 min 后跟随最近的正常分区 | [`gh_ctrl.c`](components/gh_core/gh_ctrl.c) 的 `follow` |
| 超温、低温 | 高于 35 ℃ 时强制关闭加热和补光、开启风机和侧窗，低于 5 ℃ 时相反，优先级高于手动控制 | `gh_ctrl.c` 的 `SAFE` |
| 手动控制未恢复 | 支持设置持续时间，到时自动恢复 | `gh_ctrl.c` |

## 算法的一致性

控制与估计算法位于 [`components/gh_core/`](components/gh_core)，与硬件无关。同一份 C 代码既编译到 ESP32 固件，也编译为电脑端动态库，由 `greenhouse/ccore.py` 调用，并与 Python 参考实现逐步对比。参数由 `greenhouse/export_c.py` 从 `params.py` 导出为 `gh_params.h`，不手工维护。

## Flash 分区

Flash 容量为 4 MB，分区定义见 [`partitions.csv`](partitions.csv)：

| 分区 | 大小 | 用途 |
|---|---|---|
| `ota_0`、`ota_1` | 各 1.2 MB | 固件双分区，升级时交替使用 |
| `nvs` | 16 KB | 设定计划、偏差估计与模型系数 |
| `config` | 12 KB | 出厂配置 |
| `log` | 1.6 MB | 离线日志，环形写入。每个扇区约 2.2 天擦除一次，按 10 万次擦写寿命计可使用数百年 |

出厂配置包含棚号、服务器地址、用户名和密码（键名为 `id`、`host`、`port`、`user`、`password`），与固件分离，因此同一固件可用于所有控制器。仿真时由 `esp.py` 写入。

## 环境搭建

以下步骤适用于 Windows，安装路径中不能包含中文和空格。

1. 下载并解压 [ESP-IDF 5.5.7](https://github.com/espressif/esp-idf/releases/tag/v5.5.7)，设置环境变量 `IDF_TOOLS_PATH` 指定工具的安装目录，然后在 ESP-IDF 目录中执行：

   ```powershell
   python tools/idf_tools.py install xtensa-esp-elf cmake ninja esp-rom-elfs qemu-xtensa
   ```
   ```powershell
   python tools/idf_tools.py install-python-env
   ```

2. 将项目根目录的 `local.example.json` 复制为 `local.json`，填写本机路径。

## 编译与运行

```powershell
python firmware/esp.py build
```
```powershell
python firmware/esp.py run
```

首次编译需要数分钟，之后为增量编译。`run` 仅启动控制器；运行完整系统请使用根目录的 `demo.py`。

版本号在 [`CMakeLists.txt`](CMakeLists.txt) 中定义。远程升级时，在网页端“我的 → 控制器”中上传编译生成的 `greenhouse.bin`。`python firmware/esp.py renumber 1.1.0 新固件.bin` 可另存一份仅修改版本号的固件，用于演示升级过程。

## 移植到实物硬件

目标硬件为 ESP32-DevKitC。控制、校准、存储和消息处理代码不需要修改，需要调整的部分如下：

| 项目 | 位置 | 修改内容 |
|---|---|---|
| 网络接口 | [`main/board.c`](main/board.c) 的 `board_net_start` | QEMU 使用虚拟以太网，实物改为 Wi-Fi：使用 `esp_wifi` 连接路由器，并处理断线重连 |
| 中断处理 | [`main/board.c`](main/board.c) 的 `quiet_lines` | 仅用于规避 QEMU 的问题：QEMU 复位芯片时不清除中断线状态，残留中断会导致启动时反复异常。实物复位时会清除，该函数可以删除，保留也不影响运行 |
| 串口引脚 | [`main/board.h`](main/board.h) | 按实际接线核对 `BUS_TX`、`BUS_RX`。日志使用串口 0，即 USB 串口 |
| RS485 方向控制 | [`main/bus.c`](main/bus.c) 的 `uart_set_pin` | RS485 为半双工，需要控制收发方向：将第四个参数改为 `BUS_DE`，并调用 `uart_set_mode(PORT, UART_MODE_RS485_HALF_DUPLEX)`。使用自动换向的模块时无需该引脚 |
| 出厂配置 | Flash 的 `config` 分区 | 使用 ESP-IDF 的 `nvs_partition_gen` 生成并写入，格式参考 [`esp.py`](esp.py) 的 `nvs`。QEMU 中的 `10.0.2.2` 指向本机，实物应填写服务器的局域网地址。MQTT 服务器须开放监听并设置密码 |
| Wi-Fi 名称与密码 | 同上 | 保存在 `config` 分区，并在 [`main/store.c`](main/store.c) 中增加两个键的读取 |
| 时间同步 | [`main/bus.c`](main/bus.c) | 仿真时从气象站寄存器读取时间，以支持加速运行。实物改用 SNTP，并换算为自 1970 年起的当地时间分钟数 |
| 升级传输加密 | [`main/update.c`](main/update.c)、`sdkconfig.defaults` | 后端前置 HTTPS，地址改为 `https://`，删除 `CONFIG_ESP_HTTPS_OTA_ALLOW_HTTP`，并将证书编译到固件中 |
| 虚拟网卡配置 | [`sdkconfig.defaults`](sdkconfig.defaults) | 删除 `CONFIG_ETH_USE_OPENETH=y` |
| 烧录 | 命令行 | 使用 ESP-IDF 的 `idf.py -p COM口 flash monitor` 代替 `esp.py run` |

传感器与执行机构的 Modbus 地址和寄存器应按实际型号修改 [`main/bus.c`](main/bus.c)，寄存器定义见[通信协议](../docs/protocol.md)。
