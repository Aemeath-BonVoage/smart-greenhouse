// 控制和核对的算法。纯 C99，不依赖 ESP-IDF，所以在电脑上也能编译，和 Python 版逐步比较。
//
// 每个仿真分钟：
//     gh_check_step  比较模型和读数，报警，用小车的结果修正读偏，决定要不要派车
//     gh_check_fix   把读偏的估计打包，交给控制
//     gh_ctrl_step   按修正后的读数算 8 种设备的开度
// 不申请内存。核对和控制的状态分开放在两个结构体里，两个任务各管一个，中间只传 gh_fix，不用加锁。
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "gh_params.h"

#ifdef __cplusplus
extern "C" {
#endif

// 设备的顺序和接口文档一致
enum { GH_U_HEAT, GH_U_FAN, GH_U_WINDOW, GH_U_CO2, GH_U_SHADE, GH_U_MIST, GH_U_LAMP, GH_U_DRIP, GH_D };

typedef struct {
    float T, RH, CO2, soil;                 // ℃，%RH，ppm，%
} gh_reading;

typedef struct {                            // 一个仿真分钟的全部读数
    uint32_t t;                             // 仿真分钟
    float To, RHo, G;                       // 室外温度 ℃、湿度 %RH、日照 W/m2
    gh_reading zone[GH_Z];                  // 没读到的区，放上一次的读数
    uint32_t ok;                            // 第 z 位为 1 表示这一分钟读到了 z 区
    uint32_t heard;                         // 第 z 位为 1 表示 z 区有回应，哪怕读数不对。有回应就还能开关它的设备
} gh_sample;

bool gh_sane(const gh_reading *r);          // 读数在不在量程里。不在的当作没读到，比如传感器坏了常见的全 0、全 1
float gh_hs(float T);                       // 饱和水汽浓度 kg/m3
float gh_ppm(float X, float T);             // CO2 从 kg/m3 换算成 ppm

typedef struct {                            // 核对的结果，给控制和显示用
    uint32_t t;
    float b[GH_Z], bc[GH_Z];                // 湿度、CO2 的读偏
    float sd[GH_Z];                         // 湿度读偏的标准差：还有多没把握
    uint32_t doubt;                         // 按位：读数突然变了、小车还没去核实的区
} gh_fix;

// ---- 控制 ----
#define GH_PLAN 6                           // 一天最多分几段

typedef struct {                            // 设定计划里的一段：从当天第几分钟起，温度 ℃，湿度 %RH
    uint32_t from;
    float T, RH;
} gh_slot;

typedef struct {
    gh_slot plan[GH_PLAN];                  // 设定计划，按时间排好。第一段之前用最后一段的
    uint32_t slots;                         // 一共几段
    float T_set, RH_set;                    // 这会儿生效的设定值
    float I[GH_Z][3];                       // 三个 PI 的积分：温度、湿度、CO2
    float light[GH_Z];                      // 今天累计的光照 mol/m2
    float u[GH_Z][GH_D];                    // 现在的开度 0～1
    float manual[GH_Z][GH_D];               // 手动的开度，负数表示自动
    uint32_t until[GH_Z][GH_D];             // 手动到什么时候交还自动，0 表示一直手动
    int32_t guard[GH_Z];                    // 保护：1 太热，-1 太冷，0 没事
    uint32_t blind[GH_Z];                   // 已经多少分钟没有能用的读数
    uint32_t t;                             // 上一次计算的时间
    uint32_t started;
} gh_ctrl;

void gh_ctrl_init(gh_ctrl *c);
void gh_ctrl_step(gh_ctrl *c, const gh_sample *s, const gh_fix *f);             // 结果在 c->u 里
const char *gh_plan_wrong(const gh_slot *plan, uint32_t slots);                 // 计划不合理就说明原因，没问题返回 NULL
void gh_plan_use(gh_ctrl *c, uint32_t t);                                       // 按 t 时刻该用的那一段定 T_set、RH_set

// ---- 核对 ----
#define GH_N 15                             // 比较最近 15 分钟的“读数 - 模型”
#define GH_HIST 32                          // 读数留 32 分钟，用来和小车的结果对时间

typedef struct {                            // 小车测完一次发回来的
    uint32_t id, zone, from, to;            // zone 是 0～3；from～to 是测量的那几分钟
    float RH, CO2;
} gh_result;

typedef struct {                            // 这一分钟发生的事
    uint32_t doubt;                         // 第 z 位为 1：z 区的读数突然变了
    float jump[GH_Z];                       // “读数 - 模型”突然变了多少
    int32_t go;                             // 派车去哪个区 0～3，-1 不派，-2 回充电点
    int32_t checked;                        // 小车核对完哪个区，-1 没有
    float rh, co2, before, after;           // 固定传感器比小车多读多少；湿度读偏的估计从多少改成多少
    int32_t late;                           // 派去哪个区的车太久没有结果，-1 没有
} gh_events;

typedef struct {
    float b[GH_Z], bc[GH_Z];                // 湿度、CO2 的读偏
    float C[GH_Z][4][4];                    // 湿度读偏和模型 3 个系数的协方差
    float P[GH_Z];                          // CO2 读偏的方差
    float coef[GH_Z][3];                    // 模型的系数：蒸腾、通风、蒸腾随光变多少。没校准时是 1、1、0
    float H[GH_Z], S[GH_Z][3];              // 模型的水汽，以及它对 3 个系数的灵敏度
    float mean[GH_Z], var[GH_Z];            // “读数 - 模型”最近一天的平均，和说不清来源的方差：越大越不信模型
    float usual[GH_Z];                      // 平时 15 分钟跳变的方差，用来定报警的门槛
    uint32_t seen[GH_Z];                    // usual 是多少分钟的平均
    float resid[GH_N][GH_Z];                // 最近 15 分钟的“读数 - 模型”
    uint32_t good[GH_Z];                    // 按位：这 15 分钟里哪些是真读到的
    float hy[GH_HIST][GH_Z], hc[GH_HIST][GH_Z];     // 湿度和 CO2 读数，留着和小车比
    uint32_t ht[GH_HIST], hok[GH_HIST];
    uint32_t quiet[GH_Z];                   // 报警以后到这个时候之前不再报
    uint32_t age, t;                        // 开机后走了几分钟；上一次计算的时间
    uint32_t started, asked;                // asked 按位：有人要求去看的区
    float th;                               // 派车的阈值
    float x;                                // 小车停的地方 m
    int32_t goal;                           // 正派去哪个区，-1 没有
    uint32_t goal_t, goal_id, hold_t;
} gh_check;

void gh_check_init(gh_check *k);
// u：上一分钟的开度。res：小车刚发回来的结果，没有就传 NULL。car_ok：小车在线
void gh_check_step(gh_check *k, const gh_sample *s, const float u[GH_Z][GH_D], const gh_result *res, bool car_ok, gh_events *e);
void gh_check_fix(const gh_check *k, gh_fix *f);

// ---- 掉电保存。读回来的数据不对就返回 false，什么都不改 ----
#define GH_SAVED_VERSION 2u                 // 下面两个结构体变了就加 1，旧数据自动作废

typedef struct {
    uint32_t version, t, slots;
    gh_slot plan[GH_PLAN];
    uint32_t until[GH_Z][GH_D];
    float light[GH_Z], manual[GH_Z][GH_D], I[GH_Z][3];
} gh_ctrl_saved;

typedef struct {
    uint32_t version, t, seen[GH_Z];
    float b[GH_Z], bc[GH_Z], coef[GH_Z][3], P[GH_Z], C[GH_Z][4][4], mean[GH_Z], var[GH_Z], usual[GH_Z];
} gh_check_saved;

void gh_ctrl_save(const gh_ctrl *c, gh_ctrl_saved *s);
bool gh_ctrl_load(gh_ctrl *c, const gh_ctrl_saved *s);
void gh_check_save(const gh_check *k, gh_check_saved *s);
bool gh_check_load(gh_check *k, const gh_check_saved *s);

#ifdef __cplusplus
}
#endif
