// 控制与校准算法。采用标准 C99 编写，不依赖 ESP-IDF，可在电脑端编译并与 Python 版逐步对比。
//
// 每个仿真分钟依次调用：
//     gh_check_step  比较模型与读数，报警，根据巡检小车的测量结果更新偏差估计，决定是否派车
//     gh_check_fix   导出偏差估计，供控制使用
//     gh_ctrl_step   按校正后的读数计算 8 种设备的开度
// 不使用动态内存。校准与控制的状态分属两个结构体，由两个任务各自维护，任务间仅传递 gh_fix，无需加锁。
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "gh_params.h"

#ifdef __cplusplus
extern "C" {
#endif

// 设备顺序与接口文档 docs/protocol.md 一致
enum { GH_U_HEAT, GH_U_FAN, GH_U_WINDOW, GH_U_CO2, GH_U_SHADE, GH_U_MIST, GH_U_LAMP, GH_U_DRIP, GH_D };

typedef struct {
    float T, RH, CO2, soil;                 // ℃，%RH，ppm，%
} gh_reading;

typedef struct {                            // 一个仿真分钟的全部读数
    uint32_t t;                             // 仿真分钟
    float To, RHo, G;                       // 室外温度 ℃、湿度 %RH、日照 W/m²
    gh_reading zone[GH_Z];                  // 无有效读数的分区保留上一次的值
    uint32_t ok;                            // 第 z 位为 1 表示分区 z 本分钟的读数有效
    uint32_t heard;                         // 第 z 位为 1 表示分区 z 有响应。读数无效但有响应时，设备仍可控制
} gh_sample;

bool gh_sane(const gh_reading *r);          // 读数是否在量程内。超出量程按读取失败处理，如传感器故障时常见的全 0、全 1
float gh_hs(float T);                       // 饱和水汽浓度，kg/m³
float gh_ppm(float X, float T);             // CO2 浓度由 kg/m³ 换算为 ppm

typedef struct {                            // 校准结果，供控制与显示使用
    uint32_t t;
    float b[GH_Z], bc[GH_Z];                // 湿度、CO2 的偏差估计，%RH、ppm
    float sd[GH_Z];                         // 湿度偏差估计的标准差，%RH
    uint32_t doubt;                         // 按位：读数突变或通信恢复后，待小车核实的分区
} gh_fix;

// ---- 控制 ----
#define GH_PLAN 6                           // 设定计划的最大时段数

typedef struct {                            // 设定计划的一个时段：起始时刻（当日第几分钟），温度 ℃，湿度 %RH
    uint32_t from;
    float T, RH;
} gh_slot;

typedef struct {
    gh_slot plan[GH_PLAN];                  // 设定计划，按时间升序；首个时段之前沿用最后一个时段
    uint32_t slots;                         // 时段数
    float T_set, RH_set;                    // 当前生效的设定值
    float I[GH_Z][3];                       // 三个 PI 回路的积分项：温度、湿度、CO2
    float light[GH_Z];                      // 当日累计光照，mol/m²
    float u[GH_Z][GH_D];                    // 当前开度，0～1
    float manual[GH_Z][GH_D];               // 手动开度，负数表示自动
    uint32_t until[GH_Z][GH_D];             // 手动截止时间，到期恢复自动控制；0 表示不限时
    int32_t guard[GH_Z];                    // 安全保护状态：1 过热，-1 过冷，0 正常
    uint32_t blind[GH_Z];                   // 无有效读数的持续时间，min
    uint32_t t;                             // 上一次计算的时间
    uint32_t started;
} gh_ctrl;

void gh_ctrl_init(gh_ctrl *c);
void gh_ctrl_step(gh_ctrl *c, const gh_sample *s, const gh_fix *f);             // 结果写入 c->u
void gh_ctrl_manual(gh_ctrl *c, uint32_t heard);                                // 将手动开度立即写入 c->u，不等待下一次计算。heard 同 gh_sample
const char *gh_plan_wrong(const gh_slot *plan, uint32_t slots);                 // 检查设定计划，有效时返回 NULL，否则返回错误说明
void gh_plan_use(gh_ctrl *c, uint32_t t);                                       // 按 t 时刻所在时段更新 T_set、RH_set

// ---- 校准 ----
#define GH_N 15                             // 残差（读数 - 模型）的窗口长度，min
#define GH_HIST 32                          // 读数缓存长度，min，用于与小车的测量时段对齐

typedef struct {                            // 小车的单次测量结果
    uint32_t id, zone, from, to;            // zone 为 0～3；from～to 为测量时段
    float RH, CO2;
} gh_result;

typedef struct {                            // 本分钟发生的事件
    uint32_t doubt;                         // 第 z 位为 1 表示分区 z 的读数突变
    float jump[GH_Z];                       // 残差的突变量，%RH
    int32_t go;                             // 派车的目标分区 0～3，-1 表示不派车，-2 表示返回充电点
    int32_t checked;                        // 完成校准的分区，-1 表示无
    float rh, co2, before, after;           // 固定传感器相对小车的偏差；湿度偏差估计更新前、后的值
    int32_t late;                           // 派车超时未返回结果的分区，-1 表示无
} gh_events;

typedef struct {
    float b[GH_Z], bc[GH_Z];                // 湿度、CO2 的偏差估计
    float C[GH_Z][4][4];                    // 湿度偏差与 3 个模型系数的协方差矩阵
    float P[GH_Z];                          // CO2 偏差估计的方差
    float coef[GH_Z][3];                    // 模型系数：蒸腾、通风、蒸腾光照调制。校准前为 1、1、0
    float H[GH_Z], S[GH_Z][3];              // 模型水汽浓度，kg/m³，及其对 3 个系数的灵敏度
    float mean[GH_Z], var[GH_Z];            // 残差近一天的均值和未解释方差；方差越大，模型的权重越低
    float usual[GH_Z];                      // 残差日常跳变的方差，用于确定突变阈值
    uint32_t seen[GH_Z];                    // usual 的统计时长，min
    float resid[GH_N][GH_Z];                // 最近 15 分钟的残差，%RH
    uint32_t good[GH_Z];                    // 按位：15 分钟窗口内读数有效的分钟
    float hy[GH_HIST][GH_Z], hc[GH_HIST][GH_Z];     // 湿度、CO2 读数缓存，用于与小车测量值比较
    uint32_t ht[GH_HIST], hok[GH_HIST];
    uint32_t quiet[GH_Z];                   // 突变报警抑制期的截止时刻，以 age 计，0 表示已结束并核对
    uint32_t rest[GH_Z];                    // 通信恢复后，该时刻起方可派车，以 age 计
    uint32_t top[GH_Z];                     // 读数处于上限时，最近一次现场测量的时刻，以 age 计，0 表示无
    float dev[GH_Z];                        // 最近一次现场校准时，残差与偏差估计之差，%RH
    uint32_t born[GH_Z];                    // 模型水汽浓度最近一次由读数重新起算的时刻，以 age 计；首次启动时视为早已起算
    uint32_t age, t;                        // 启动后的运行时长，min；上一次计算的时间
    uint32_t alive;                         // 启动前最后一次运行的时间，用于计算停机时长
    uint32_t started, asked;                // asked 按位：用户请求校准的分区
    float th;                               // 派车阈值，湿度偏差估计的方差
    float x;                                // 小车位置，距充电点的距离 m
    int32_t goal;                           // 当前派车的目标分区，-1 表示无
    uint32_t goal_t, goal_id, hold_t;
} gh_check;

void gh_check_init(gh_check *k);
// u：上一分钟的开度。res：新到的小车测量结果，无则为 NULL。car_ok：小车是否在线
void gh_check_step(gh_check *k, const gh_sample *s, const float u[GH_Z][GH_D], const gh_result *res, bool car_ok, gh_events *e);
void gh_check_fix(const gh_check *k, gh_fix *f);

// ---- 掉电保存。读回的数据无效时返回 false，当前状态不变 ----
#define GH_SAVED_VERSION 2u                 // 以下两个结构体变更时加 1，使旧数据失效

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
