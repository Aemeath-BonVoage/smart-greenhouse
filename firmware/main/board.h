// 板级相关定义集中于 board.c 和本文件。移植到实物硬件时的修改内容见 firmware/README.md
#pragma once

#define MQTT_HOST "10.0.2.2"                // 默认服务器地址，config 分区未配置时使用。QEMU 中 10.0.2.2 指向本机

#define BUS_TX 17                           // 串口 1，连接 RS485 收发器
#define BUS_RX 16
#define BUS_DE 4                            // RS485 方向控制引脚，发送时为高电平。QEMU 中未使用

void board_net_start(void);                 // 启动网络连接，断开后自动重连
