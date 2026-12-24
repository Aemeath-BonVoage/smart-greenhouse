// 和后端、小车之间的消息，格式见 docs/protocol.md。只管拼 JSON、读 JSON，不管网络，所以在电脑上也能测
#pragma once
#include "gh_core.h"

#ifdef __cplusplus
extern "C" {
#endif

// 发一条消息。topic 不带前面的 greenhouse/棚号/；json 只在这次调用里有效
typedef void (*gh_send)(void *to, const char *topic, const char *json);

typedef struct {                            // 一分钟里的全部情况。先原样存进 Flash，发的时候再拼成 JSON
    gh_sample s;
    gh_fix f;
    gh_slot plan[GH_PLAN];
    uint32_t slots, lost;                   // lost 按位：读不到的区
    float T_set, RH_set, light[GH_Z], u[GH_Z][GH_D];
    uint8_t manual[GH_Z], guard[GH_Z];      // manual 按位：哪些设备是手动的
    uint16_t left[GH_Z][GH_D];              // 还有几分钟自动交还
} gh_minute;

void gh_minute_of(gh_minute *m, const gh_ctrl *c, const gh_fix *f, const gh_sample *s, uint32_t lost);

// topic 是 state，断网时没发成、后来补发的是 past
void gh_tell_state(gh_send send, void *to, const char *topic, const gh_minute *m);

// 这一分钟发生的事，一件一条；要派车时，把任务发给小车。was、lost：上一分钟和现在读不到的区
void gh_tell_events(gh_send send, void *to, uint32_t t, const gh_events *e, uint32_t was, uint32_t lost);

// 刚开机。why 是 power、watchdog、update、rollback 或 software
void gh_tell_boot(gh_send send, void *to, uint32_t t, const char *why);

// 升级的结果。成功时 why 是 NULL
void gh_tell_update(gh_send send, void *to, uint32_t t, const char *version, const char *why);

typedef struct {                            // 有些指令控制自己办不了，记在这里，由调用的人转交
    uint32_t zones;                         // 按位：要小车去看的区
    bool update;                            // 要升级：从后端的 port 端口下载 file，应该是 to 版
    uint32_t port;
    char file[64], to[32];
    const char *version;                    // 现在是哪一版，由调用的人填
    bool busy;                              // 正在升级，由调用的人填
} gh_ask;

// 执行后端发来的一条指令，并答复
void gh_do_command(gh_send send, void *to, const char *json, gh_ctrl *c, gh_ask *ask);

// 读小车发回来的结果，缺了什么或者数不正常就返回 false
bool gh_read_result(const char *json, gh_result *r);

#ifdef __cplusplus
}
#endif
