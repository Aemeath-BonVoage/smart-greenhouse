// 任务间接口。任务之间仅通过队列传递数据，不共享变量，无需加锁
//
//     总线 ──读数──→ 校准 ──偏差──→ 控制 ──开度──→ 总线
//       └────────读数────────────→ 控制
//     校准、控制 ──状态、事件──→ 离线日志（Flash）──→ 通信
//     通信 ──指令──→ 控制        通信 ──小车测量结果──→ 校准
#pragma once
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "gh_core.h"
#include "gh_msg.h"

typedef struct {
    gh_sample s;
    float u[GH_Z][GH_D];                    // 设备当前的实际开度
    uint32_t lost;                          // 按位：连续 3 次读取失败的分区
    bool ready;                             // 各分区均已读取到数据或已判定为通信中断。启动后首次读取失败时最多延迟 2 分钟
} reading;

typedef struct {
    uint32_t t;
    float u[GH_Z][GH_D];
} output;

#define COMMAND_MAX 384                     // 单条指令的最大长度，字节

// 前五个队列长度为 1，新数据覆盖旧数据
extern QueueHandle_t q_check, q_control;    // reading    总线 → 校准、控制
extern QueueHandle_t q_fix;                 // gh_fix     校准 → 控制
extern QueueHandle_t q_output;              // output     控制 → 总线
extern QueueHandle_t q_result;              // gh_result  通信 → 校准
extern QueueHandle_t q_command;             // 字符串     通信 → 控制，最多缓存 8 条
extern TaskHandle_t h_check;                // 控制任务以任务通知转交校准任务：用户请求校准的分区（按位）
extern const char *boot_why;                // 本次启动的原因：power、watchdog、update、rollback、software

// 重启前先置位 CLOSING；校准与控制任务检测到后保存状态，再置位各自的完成标志
extern EventGroupHandle_t g_close;
#define CLOSING 1
#define CHECK_SAVED 2
#define CONTROL_SAVED 4
static inline bool closing(uint32_t mine) { return (xEventGroupGetBits(g_close) & (CLOSING | mine)) == CLOSING; }

void bus_task(void *arg);
void check_task(void *arg);
void control_task(void *arg);
void net_task(void *arg);

uint32_t bus_now(void);                     // 当前时间，分钟。取得时间前为 0

// ---- net.c ----
void net_init(void);
void net_keep(void *to, const char *topic, const char *json);      // 事件：先写入 Flash 再发送，不丢失
void net_now(void *to, const char *topic, const char *json);       // 指令响应、派车：立即发送；此类消息过期无效，离线时直接丢弃
void net_wake(void);                        // 通知通信任务有新数据待发送
bool net_car(void);                         // 巡检小车是否在线

// ---- log.c：离线日志 ----
enum { LOG_MINUTE = 1, LOG_EVENT = 2 };
typedef struct {
    uint32_t seq, kind, crc;                // seq 从 1 递增；crc 覆盖 seq、kind 和 data
    uint8_t data[496];                      // LOG_MINUTE 时为 gh_minute，LOG_EVENT 时为 JSON
    uint32_t sent;                          // 擦除后为全 1，发送成功后写为 0
} record;
void log_init(void);
uint32_t log_time(void);                    // 掉电前最后一条分钟记录的时间，无记录时为 0
void log_put(uint32_t kind, const void *data, size_t n);
bool log_next(record *r, bool *live);       // 取下一条待发送的记录。live：该记录为实时状态，而非续传
void log_done(const record *r);

// ---- store.c：掉电保存与出厂配置 ----
typedef struct {
    char id[17], host[64], user[33], password[65];
    uint16_t port;
    char ssid[33], key[65];                 // Wi-Fi 名称和密码，仅实物开发板使用
} config;
extern config conf;
void store_init(void);
bool store_load(const char *key, void *data, size_t n);
void store_save(const char *key, const void *data, size_t n);

// ---- clock.c：网络对时，编译选项为 GH_CLOCK_SNTP ----
void clock_init(uint32_t last);             // last 为掉电前的时间，取自离线日志
uint32_t clock_minute(void);                // 自 1970 年起的当地时间分钟数，未取得时间时为 0

// ---- update.c：远程升级 ----
const char *update_boot(void);              // 启动时调用。本次启动与升级有关时返回 update 或 rollback，否则返回 NULL
void update_watch(bool up);                 // 由通信任务周期调用：监视新固件的试运行，异常时回滚
void update_start(const gh_ask *a);
bool update_busy(void);
