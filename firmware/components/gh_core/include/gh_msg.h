// 与后端、巡检小车之间的消息，格式见 docs/protocol.md。仅负责 JSON 的生成与解析，不涉及网络，可在电脑端测试
#pragma once
#include "gh_core.h"

#ifdef __cplusplus
extern "C" {
#endif

// 发送一条消息。topic 不含前缀 greenhouse/棚号/；json 仅在本次调用期间有效
typedef void (*gh_send)(void *to, const char *topic, const char *json);

typedef struct {                            // 一分钟的完整状态。以二进制写入 Flash，发送时再生成 JSON
    gh_sample s;
    gh_fix f;
    gh_slot plan[GH_PLAN];
    uint32_t slots, lost;                   // lost 按位：通信中断的分区
    float T_set, RH_set, light[GH_Z], u[GH_Z][GH_D];
    uint8_t manual[GH_Z], guard[GH_Z];      // manual 按位：处于手动模式的设备
    uint16_t left[GH_Z][GH_D];              // 距恢复自动控制的剩余时间，min
} gh_minute;

void gh_minute_of(gh_minute *m, const gh_ctrl *c, const gh_fix *f, const gh_sample *s, uint32_t lost);

// topic：实时状态为 state，断网后续传的历史状态为 past
void gh_tell_state(gh_send send, void *to, const char *topic, const gh_minute *m);

// 逐条发送本分钟的事件，需派车时向小车下发任务。was、lost：上一分钟和当前通信中断的分区
void gh_tell_events(gh_send send, void *to, uint32_t t, const gh_events *e, uint32_t was, uint32_t lost);

// 上报启动事件。why 为 power、watchdog、update、rollback 或 software
void gh_tell_boot(gh_send send, void *to, uint32_t t, const char *why);

// 上报升级结果。成功时 why 为 NULL
void gh_tell_update(gh_send send, void *to, uint32_t t, const char *version, const char *why);

typedef struct {                            // 控制模块无法直接执行的请求，由调用方转交
    uint32_t zones;                         // 按位：请求校准的分区
    bool update;                            // 请求升级：从后端 port 端口下载 file，目标版本为 to
    uint32_t port;
    char file[64], to[32];
    const char *version;                    // 当前固件版本，由调用方填写
    bool busy;                              // 是否正在升级，由调用方填写
    uint32_t deaf;                          // 按位：最近一次读取时从站无响应的分区，由调用方填写
} gh_ask;

// 执行后端下发的一条指令，并发送响应。设定计划或手动状态有变更时返回 true
bool gh_do_command(gh_send send, void *to, const char *json, gh_ctrl *c, gh_ask *ask);

// 解析小车测量结果，字段缺失或数值异常时返回 false
bool gh_read_result(const char *json, gh_result *r);

#ifdef __cplusplus
}
#endif
