// 与硬件平台有关的接口。平台由编译选项 GH_BOARD 决定：board_qemu.c 用于 QEMU，board_esp32.c 用于实物开发板；引脚和时间来源见 Kconfig.projbuild
#pragma once

#define MQTT_HOST "10.0.2.2"                // 默认服务器地址，config 分区未配置时使用。QEMU 中 10.0.2.2 指向本机

void board_net_start(void);                 // 启动网络连接，断开后自动重连
