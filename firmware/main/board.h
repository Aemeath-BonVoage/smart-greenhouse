// 和板子有关的都在 board.c 和这里。换成真芯片时只改这两个文件，见 README.md 的“换成真芯片要改哪里”
#pragma once

#define MQTT_HOST "10.0.2.2"                // 服务器地址，config 分区里没写时用这个。QEMU 里 10.0.2.2 就是这台电脑

#define BUS_TX 17                           // 串口 1，接 RS485 收发芯片
#define BUS_RX 16
#define BUS_DE 4                            // RS485 的方向控制脚：发的时候是高电平。QEMU 里没有用

void board_net_start(void);                 // 连上网，断了自己重连
