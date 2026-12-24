// 由 greenhouse/export_c.py 生成，不要手改。数值和 greenhouse/params.py 一致
#pragma once

#define GH_Z 4  // 区数
#define GH_DAY 1440  // 一天的分钟数
#define GH_DT 60.0f  // 控制周期 s

#define GH_CQ 30000.0f  // 热容 J/(m2 K)
#define GH_CAO 6.1f  // 散热 W/(m2 K)
#define GH_CQV 1290.0f  // 空气热容 J/(m3 K)
#define GH_CRAD 0.2f  // 吸收日照的比例
#define GH_CH 4.1f  // 平均高度 m
#define GH_LEAK 7.5e-05f  // 漏风 m/s
#define GH_CEV 0.0036f  // 蒸腾系数 m/s
#define GH_PHO 3.55e-09f  // 光合用光的效率 kg/J
#define GH_GAM 5.2e-05f  // CO2 降到这个浓度光合就停 kg/m3
#define GH_MIX_V 0.002f  // 相邻两区的换气 m/s
#define GH_HEAT 220.0f  // 最大加热 W/m2
#define GH_FAN 0.0075f  // 风机的最大通风 m/s
#define GH_WINDOW 0.03f  // 侧窗的最大通风 m/s
#define GH_SHADE 0.5f  // 遮阳挡掉的光
#define GH_MIST 7e-05f  // 最大喷雾 kg/(m2 s)
#define GH_PAR 1.35f  // 1 W/m2 日照合棚内多少 umol/(m2 s)
#define GH_LAMP 150.0f  // 补光灯的光 umol/(m2 s)
#define GH_LAMP_W 60.0f  // 补光灯的热 W/m2
#define GH_LIGHT_SET 15.0f  // 每天的光照目标 mol/m2
#define GH_WORTH 12.0f  // 作物多吸收 1 kg CO2 的价值是气价的几倍

static const float GH_F_EV[GH_Z] = {0.9f, 1.1f, 1.0f, 0.95f};  // 各区作物多少不同
static const float GH_F_U[GH_Z] = {1.15f, 1.0f, 1.0f, 1.15f};  // 两头的区散热多
static const float GH_F_LEAK[GH_Z] = {6.0f, 1.0f, 1.0f, 1.0f};  // 靠门的 1 区漏风多
static const float GH_ZONE_X[GH_Z] = {6.0f, 18.0f, 30.0f, 42.0f};  // 测点离充电点多远 m

// 三个 PI 的增益和积分时间，阶跃试验加 SIMC 公式算出来的
#define GH_KP_T 0.207121025f  // 温度
#define GH_TI_T 2640.0f
#define GH_KP_RH 0.0239340013f  // 湿度
#define GH_TI_RH 900.0f
#define GH_KP_C 0.0038626558f  // CO2
#define GH_TI_C 2640.0f

// 核对用的滤波器
#define GH_R 0.1f  // 小车一次测量的方差
#define GH_Q 0.00125f  // 读偏每分钟增加的方差
#define GH_QA 1.73611111e-08f  // 模型的系数每分钟增加的方差
#define GH_RM 30.0f  // 模型自己的误差，方差至少这么大
#define GH_SD 0.15f  // 模型的系数一开始可能差多少
#define GH_TH 1.2f  // 湿度读偏的方差超过它就派车
#define GH_LIMIT 2.5f  // 15 分钟里至少变这么多 %RH 才报警
#define GH_TIMES 4.0f  // 还要比平时大这么多倍
