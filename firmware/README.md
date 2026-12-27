# ESP32 固件

控制器固件采用 C 语言编写，基于 ESP-IDF 5.5.7 和 FreeRTOS，可在乐鑫提供的 QEMU 仿真器或 ESP32 开发板上运行，两者使用同一套测试程序。

## 任务划分

| 任务 | 优先级 | 核心 | 功能 |
|---|---|---|---|
| `bus` 总线 | 8 | 1 | Modbus-RTU 主站：读取 4 个分区和气象站，写入 8 种设备的开度 |
| `check` 校准 | 7 | 1 | 状态估计、突变检测、小车调度，更新测量偏差与模型系数 |
| `control` 控制 | 6 | 1 | 执行指令，按校正值计算设备开度 |
| `net` 通信 | 2 | 0 | MQTT 上报与指令接收，自动重连 |

读数、偏差估计、开度、指令和小车测量结果经队列传递，校准请求采用任务通知，指令响应和派车指令经消息缓冲区交由通信任务立即发送，状态与事件经离线日志转交通信任务。通信任务运行在另一个核心，优先级低于其余三个任务，网络延迟不影响控制周期。远程升级期间另创建任务 `update`（优先级 1，0 号核），负责下载和写入固件。

## 异常处理

| 异常 | 处理方式 | 代码 |
|---|---|---|
| 网络中断 | 本地控制不受影响。每分钟的状态和事件先写入 Flash 再发送，收到服务器确认后标记完成；网络恢复后，积压较多时先上报当前状态，再续传历史数据，最多保存约 2.2 天 | [`main/log.c`](main/log.c) |
| 掉电 | 设定计划与手动控制状态在变更时保存，偏差估计与模型系数在派车、校准和待校准状态变化时保存，此外每小时保存一次，上电后恢复；停机 3 min 以上时，启动 30 min 后派小车逐区校准；未发送的数据不丢失 | [`main/store.c`](main/store.c) |
| 任务阻塞 | 看门狗在 10 s 后复位芯片 | `sdkconfig.defaults` |
| 升级失败 | 新固件写入备用分区，校验通过后切换。新固件在 5 min 内未连接服务器、未读取到总线数据，或中途异常复位时，自动回滚到原版本 | [`main/update.c`](main/update.c) |
| 传感器通信中断 | 连续 3 次读取失败时上报，该分区设备保持原开度；通信恢复后派小车现场校准，反复中断时待通信稳定后再派车 | [`main/bus.c`](main/bus.c) |
| 传感器读数无效 | 丢弃超出量程的读数。设备先保持原开度，30 min 后跟随最近的正常分区 | [`gh_ctrl.c`](components/gh_core/gh_ctrl.c) 的 `follow` |
| 超温、低温 | 高于 35 ℃ 时强制关闭加热和补光、开启风机和侧窗；低于 5 ℃ 时强制开启加热、关闭风机和侧窗。优先级高于手动控制 | `gh_ctrl.c` 的 `SAFE` |
| 手动控制未恢复 | 支持设置持续时间，到时自动恢复 | `gh_ctrl.c` |
| 对无响应的分区手动控制 | 指令返回失败并说明原因 | [`gh_msg.c`](components/gh_core/gh_msg.c) |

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

出厂配置包含棚号、服务器地址、MQTT 用户名和密码、Wi-Fi 名称和密码（键名为 `id`、`host`、`port`、`user`、`password`、`ssid`、`key`），与固件分离，因此型号相同的控制器可使用同一固件。配置由 `esp.py` 写入。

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

首次编译需要数分钟，之后为增量编译。运行平台、总线引脚等选项定义在 [`main/Kconfig.projbuild`](main/Kconfig.projbuild) 中。`run` 仅启动控制器；运行完整系统请使用根目录的 `demo.py`。

版本号在 [`CMakeLists.txt`](CMakeLists.txt) 中定义。远程升级时，在网页端“我的 → 控制器”中上传编译生成的 `greenhouse.bin`。`python firmware/esp.py renumber 1.1.0 新固件.bin` 可另存一份仅修改版本号的固件，用于演示升级过程。开发板须使用开发板固件，即添加参数 `--board` 另存的文件，或编译时提示的 `-board` 目录中的 `greenhouse.bin`；QEMU 固件无法在开发板上运行，升级后将自动回滚。

## 连接实物开发板

同一套源码可编译为 QEMU 固件和开发板固件，两者的主要区别在联网部分：QEMU 使用虚拟以太网，开发板使用 Wi-Fi，由编译选项 `GH_BOARD` 决定。大棚仍由仿真程序代替，通过 USB 转 TTL 模块与开发板的串口通信，无需传感器即可验证控制器硬件。

### 硬件

- ESP32-DevKitC 开发板，模组为 ESP32-WROOM-32E，Flash 容量 4 MB
- USB 转 TTL 模块，3.3 V 电平，例如 CP2102。兼有 RS485、RS232 功能的模块，须先通过模块上的开关设为 USB 转 TTL
- 支持数据传输的 USB 线，3 根杜邦线

### 接线

| 开发板 | USB 转 TTL 模块 | 用途 |
|---|---|---|
| GPIO17 | RXD | 开发板发送 |
| GPIO16 | TXD | 开发板接收 |
| GND | GND | 共地 |

模块的 5V 和 3V3 引脚不连接，开发板由自身的 USB 口供电。开发板和模块分别接入电脑的 USB 口。首次使用时，如设备管理器中未出现对应的串口，需按 USB 芯片型号安装驱动程序：[CP210x](https://www.silabs.com/developer-tools/usb-to-uart-bridge-vcp-drivers) 或 [CH340](https://www.wch.cn/downloads/CH341SER_EXE.html)。

### 网络

开发板与电脑须处于同一局域网。ESP32 仅支持 2.4 GHz 频段；本固件不支持需要网页登录或账号认证的网络（例如校园网）。没有合适的网络时，可使用以下任一方式：

- 手机热点：频段设为 2.4 GHz，电脑和开发板均接入该热点。
- Windows 移动热点：频段设为 2.4 GHz，开发板接入该热点，启动演示时添加参数 `--host 192.168.137.1`。

### 运行

1. 编译开发板固件：

   ```powershell
   python firmware/esp.py build --board
   ```

2. 启动演示，1 号棚由开发板控制。首次运行时输入 Wi-Fi 名称和密码，保存于 `local.json`；程序自动识别两个串口，并烧录固件和出厂配置：

   ```powershell
   python demo.py --board
   ```

开发板的日志保存在 `logs/esp32-1.log`。单独烧录和查看日志使用 `python firmware/esp.py flash` 和 `python firmware/esp.py monitor`，须先退出演示，避免占用串口。

演示掉电重启时，按 `r` 键复位开发板；直接断开电源时，应同时拔下开发板和 USB 转 TTL 模块，否则模块会经信号线向开发板供电。

### 在开发板上测试

固件测试和系统联调测试可在开发板上运行，以环境变量依次指定开发板和 USB 转 TTL 模块的串口（下例为 COM8 和 COM9，须按实际修改）；两台控制器同时接入的测试需要两块开发板，自动跳过。须先按上文运行一次演示，确认固件和后端已编译、Wi-Fi 配置已保存，然后退出演示；测试会改写板上的固件和出厂配置，并清除已保存的数据，下次启动演示时自动重新烧录。全部测试约需 15 分钟，首次运行时另需编译看门狗和断线重连的测试固件。

```powershell
$env:GH_TEST_BOARD = 'COM8 COM9'; .venv\Scripts\python -m pytest tests/test_esp32.py tests/test_system.py -q; Remove-Item Env:GH_TEST_BOARD
```

### 常见问题

| 现象 | 处理方法 |
|---|---|
| 未找到开发板 | 更换支持数据传输的 USB 线；仍无法识别时，按住板上的 BOOT 键重新运行，显示“烧录完成”后松开 |
| 日志显示 waiting for download | 开发板处于下载模式。松开 BOOT 键，按板上的 EN 键复位 |
| 日志显示未找到网络或认证失败 | 核对 Wi-Fi 名称和密码，确认路由器已开启 2.4 GHz 频段。重新输入：`python firmware/esp.py flash --wifi` |
| Wi-Fi 已连接，但控制器离线 | 核对启动时显示的本机地址，电脑连接多个网络时用 `--host` 指定开发板可访问的地址。Windows 防火墙弹出提示时，允许 `mosquitto` 和 `greenhouse-server` 访问；如此前已拒绝，在系统的“允许应用通过防火墙”设置中勾选。部分公共 Wi-Fi 禁止设备互访，可改用热点 |
| 控制器在线，但时间不推进 | 检查 TXD 与 RXD 是否交叉连接、是否共地 |

## 接入实际大棚

除连接开发板外，还需完成以下修改：

| 项目 | 修改内容 |
|---|---|
| 传感器与执行机构 | 按实际型号修改 [`main/bus.c`](main/bus.c) 中的从站地址、寄存器和换算系数，现有定义见[通信协议](../docs/protocol.md) |
| RS485 总线 | 串口经 RS485 收发器接入总线。收发器需要控制方向时，在 [`sdkconfig.board`](sdkconfig.board) 中设置 `CONFIG_GH_BUS_DE`；波特率由 `CONFIG_GH_BUS_BAUD` 设置 |
| 时间来源 | 设置 `CONFIG_GH_CLOCK_SNTP=y`，由气象站寄存器改为网络对时，对时服务器由 `CONFIG_GH_NTP_SERVER` 设置。首次运行时，完成对时后才开始控制；此后启动 30 s 仍未对时的，从掉电前的时间继续运行 |
| 出厂配置 | 按[部署说明](../deploy/README.md)设置 MQTT 用户名和密码，然后执行 `python firmware/esp.py flash --host 服务器地址 --id 棚号` |
| 升级传输加密 | 后端前置 HTTPS，将 [`main/update.c`](main/update.c) 中的地址改为 `https://`，删除 `CONFIG_ESP_HTTPS_OTA_ALLOW_HTTP`，并将证书编译到固件中 |
