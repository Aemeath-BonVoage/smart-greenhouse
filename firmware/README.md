# ESP32 控制器

C 写的控制程序，用 ESP-IDF 5.5.7 和 FreeRTOS，在乐鑫的 QEMU 里运行。没有在实物板上跑过。

## 四个任务

| 任务 | 优先级 | 在哪个核 | 做什么 |
|---|---|---|---|
| `bus` 总线 | 8 | 1 | 用 Modbus-RTU 读 4 个区和气象站，把 8 种设备的开度写回去 |
| `check` 核对 | 7 | 1 | 模型和读数比，报警，派小车，更新读偏和模型的系数 |
| `control` 控制 | 6 | 1 | 执行指令，按修正后的读数算开度 |
| `net` 联网 | 2 | 0 | MQTT 上报、收指令，断了自动重连 |

任务之间只用队列传数据，不共用变量。联网在另一个核、优先级最低，网络再慢也不耽误控制。

## 出了事怎么办

| 出什么事 | 控制器怎么做 | 代码 |
|---|---|---|
| 断网 | 控制照常。每分钟的情况和发生的事先写进 Flash 再发，服务器确认收到了才算完；接上以后先报现在的情况，再把缺的补齐，最多攒两天多 | [`main/log.c`](main/log.c) |
| 断电 | 设定计划、手动的设备、读偏和模型系数都存着，上电后接着用；没发完的数据也还在 | [`main/store.c`](main/store.c) |
| 任务卡死 | 10 秒后看门狗重启芯片 | `sdkconfig.defaults` |
| 升级 | 下到另一块程序区，校验通过才切换。新程序 5 分钟内没连上服务器、没管过大棚，或者中途死机，自动退回旧的 | [`main/update.c`](main/update.c) |
| 传感器断线 | 连续 3 次读不到就报，设备保持原来的开度 | [`main/bus.c`](main/bus.c) |
| 传感器坏了，读数乱跳 | 超出量程的读数不用。设备先保持原样，半小时后跟着旁边的好区走 | [`gh_ctrl.c`](components/gh_core/gh_ctrl.c) 的 `follow` |
| 太热、太冷 | 高于 35 ℃ 强制关加热和补光、开风机和侧窗，低于 5 ℃ 反过来，手动也不例外 | `gh_ctrl.c` 的 `SAFE` |
| 手动开了忘记关 | 可以定时，到点自动交还 | `gh_ctrl.c` |

## 算法只有一份

控制和核对的算法在 [`components/gh_core/`](components/gh_core)，不碰任何硬件。同一份 C 代码既编进 ESP32，也编成电脑上的库给 Python 用（`greenhouse/ccore.py`），所以能和 Python 版逐步对比。参数由 `greenhouse/export_c.py` 从 `params.py` 导出成 `gh_params.h`，不手抄。

## Flash 怎么分

4 MB，见 [`partitions.csv`](partitions.csv)：两块程序区各 1.2 MB，升级时轮流用；设定和读偏 16 KB；出厂配置 12 KB；剩下 1.6 MB 是上面说的断网数据，循环着写，每个扇区两天多擦一次，十万次够用几百年。

出厂配置里是棚号、服务器地址、用户名和密码（键名 `id`、`host`、`port`、`user`、`password`），和程序分开，所以同一份程序能装进所有的控制器。仿真时由 `esp.py` 写进去。

## 装工具（Windows）

路径里不要有中文和空格。

1. 下载 [ESP-IDF 5.5.7](https://github.com/espressif/esp-idf/releases/tag/v5.5.7) 解压，设环境变量 `IDF_TOOLS_PATH` 指定工具装在哪里，然后在它的目录里运行：

   ```powershell
   python tools/idf_tools.py install xtensa-esp-elf cmake ninja esp-rom-elfs qemu-xtensa
   python tools/idf_tools.py install-python-env
   ```

2. 把项目根目录的 `local.example.json` 复制成 `local.json`，改成自己的路径。

## 编译和运行

```powershell
python firmware/esp.py build
python firmware/esp.py run
```

第一次编译要几分钟，以后只编改动的文件。`run` 单独运行时没有大棚可控，要看整套，用根目录的 `demo.py`。

版本号写在 [`CMakeLists.txt`](CMakeLists.txt) 里。升级时在网页“我的 → 控制器”里上传编译出来的 `greenhouse.bin`。只想看看升级的过程，可以用 `python firmware/esp.py renumber 1.1.0 新程序.bin` 另存一份只改了版本号的。

## 换成真芯片要改哪里

现在只在 QEMU 里跑过。买了 ESP32-DevKitC 以后，照这张表改。控制、核对、存储、消息这些代码都不用动。

| 改什么 | 在哪里 | 怎么改 |
|---|---|---|
| 联网 | [`main/board.c`](main/board.c) 的 `board_net_start` | QEMU 用的是虚拟网口，换成 Wi-Fi：`esp_wifi` 连上路由器，断了重连 |
| 中断补丁 | [`main/board.c`](main/board.c) 的 `quiet_lines` | **只有仿真器才需要，可以整段删掉，留着也没有影响。** QEMU 重启芯片时不把中断线放下来，残留的中断会让芯片开机时反复崩溃；真芯片重启时会自己复位 |
| 串口引脚 | [`main/board.h`](main/board.h) | 核对 `BUS_TX`、`BUS_RX` 和实际接线。日志走串口 0，就是 USB 那根线 |
| RS485 方向脚 | [`main/bus.c`](main/bus.c) 里的 `uart_set_pin` | RS485 是半双工，收发芯片要有人告诉它现在是发还是收。把第四个参数换成 `BUS_DE`，再加一句 `uart_set_mode(PORT, UART_MODE_RS485_HALF_DUPLEX)`。带自动换向的模块不用接这根脚 |
| 棚号、服务器地址、密码 | Flash 的 `config` 分区 | 用 ESP-IDF 的 `nvs_partition_gen` 做一块写进去，样子照 [`esp.py`](esp.py) 的 `nvs`。QEMU 里 `10.0.2.2` 就是这台电脑，真板子要写服务器在局域网里的地址。MQTT 服务器也要放开监听、设密码 |
| Wi-Fi 的名字和密码 | 同上 | 也放进 `config` 分区，在 [`main/store.c`](main/store.c) 里多读两个键 |
| 时间 | [`main/bus.c`](main/bus.c) | 现在从气象站的寄存器里读，这样仿真能走得比真实时间快。真板子改用 SNTP 对时，换算成当地时间从 1970 年起的分钟数 |
| 升级走 https | [`main/update.c`](main/update.c) 和 `sdkconfig.defaults` | 后端前面加一层 https，地址改成 `https://`，去掉 `CONFIG_ESP_HTTPS_OTA_ALLOW_HTTP`，把证书编进程序 |
| 虚拟网口的配置 | [`sdkconfig.defaults`](sdkconfig.defaults) | 删掉 `CONFIG_ETH_USE_OPENETH=y` |
| 烧录 | 命令行 | 不用 `esp.py run`，改用 ESP-IDF 的 `idf.py -p COM口 flash monitor` |

传感器和设备的 Modbus 地址、寄存器要按买来的型号改 [`main/bus.c`](main/bus.c) 里的读写，对照 [接口文档](../docs/protocol.md)。
