// 几个任务之间的接口。任务之间只用队列传数据，不共用变量，所以不用加锁
//
//     总线 ──读数──→ 核对 ──读偏──→ 控制 ──开度──→ 总线
//       └────────读数────────────→ 控制
//     核对、控制 ──状态、事件──→ 黑匣子（Flash）──→ 联网
//     联网 ──指令──→ 控制        联网 ──小车的结果──→ 核对
#pragma once
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "gh_core.h"
#include "gh_msg.h"

typedef struct {
    gh_sample s;
    float u[GH_Z][GH_D];                    // 设备现在真正的开度
    uint32_t lost;                          // 按位：连续 3 次读不到的区
} reading;

typedef struct {
    uint32_t t;
    float u[GH_Z][GH_D];
} output;

#define COMMAND_MAX 384                     // 一条指令最多多少字节

// 前五个都只留最新的一份，后来的盖掉前面的
extern QueueHandle_t q_check, q_control;    // reading    总线 → 核对、控制
extern QueueHandle_t q_fix;                 // gh_fix     核对 → 控制
extern QueueHandle_t q_output;              // output     控制 → 总线
extern QueueHandle_t q_result;              // gh_result  联网 → 核对
extern QueueHandle_t q_command;             // 字符串     联网 → 控制，最多排 8 条
extern TaskHandle_t h_check;                // 控制用任务通知告诉核对：有人要求去看哪几个区（按位）
extern const char *boot_why;                // 这次为什么开机：power、watchdog、update、rollback、software

// 要重启时先立 CLOSING，核对和控制看到了就把手上的存好，再立自己的那一位
extern EventGroupHandle_t g_close;
#define CLOSING 1
#define CHECK_SAVED 2
#define CONTROL_SAVED 4
static inline bool closing(uint32_t mine) { return (xEventGroupGetBits(g_close) & (CLOSING | mine)) == CLOSING; }

void bus_task(void *arg);
void check_task(void *arg);
void control_task(void *arg);
void net_task(void *arg);

uint32_t bus_now(void);                     // 现在是哪一分钟。时间是从气象站读来的，还没读到时是 0

// ---- net.c ----
void net_init(void);
void net_keep(void *to, const char *topic, const char *json);      // 事件：先存进 Flash 再发，不会丢
void net_now(void *to, const char *topic, const char *json);       // 答复、派车：马上发，没连上就算了，过时了也没用
void net_wake(void);                        // 有新的要发
bool net_car(void);                         // 小车在线

// ---- log.c：黑匣子 ----
enum { LOG_MINUTE = 1, LOG_EVENT = 2 };
typedef struct {
    uint32_t seq, kind, crc;                // 编号从 1 往上加；crc 管 seq、kind 和 data
    uint8_t data[496];                      // LOG_MINUTE 是 gh_minute，LOG_EVENT 是 JSON
    uint32_t sent;                          // 刚擦完是全 1，发成功以后写成 0
} record;
void log_init(void);
void log_put(uint32_t kind, const void *data, size_t n);
bool log_next(record *r, bool *live);       // 下一条还没发成的。live：就是现在的情况，不是补发
void log_done(const record *r);

// ---- store.c：掉电保存，和出厂时写好的配置 ----
typedef struct {
    char id[17], host[64], user[33], password[65];
    uint16_t port;
} config;
extern config conf;
void store_init(void);
bool store_load(const char *key, void *data, size_t n);
void store_save(const char *key, const void *data, size_t n);

// ---- update.c：远程升级 ----
const char *update_boot(void);              // 开机时调用。这次开机和升级有关就返回 update 或 rollback，否则是 NULL
void update_watch(bool up);                 // 联网任务一直调用：升级后头几分钟看新程序行不行，不行就退回去
void update_start(const gh_ask *a);
bool update_busy(void);
