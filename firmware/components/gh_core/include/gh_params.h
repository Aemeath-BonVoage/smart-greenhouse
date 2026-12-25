// 由 greenhouse/export_c.py 自动生成，请勿手动修改。数值与 greenhouse/params.py 一致
#pragma once

#define GH_Z 4  // 分区数
#define GH_DAY 1440  // 每日分钟数
#define GH_DT 60.0f  // 控制周期 s

#define GH_CQ 30000.0f  // 热容 J/(m²·K)
#define GH_CAO 6.1f  // 围护结构传热系数 W/(m²·K)
#define GH_CQV 1290.0f  // 空气体积热容 J/(m³·K)
#define GH_CRAD 0.2f  // 太阳辐射吸收比例
#define GH_CH 4.1f  // 平均高度 m
#define GH_LEAK 7.5e-05f  // 漏风量 m/s
#define GH_CEV 0.0036f  // 蒸腾系数 m/s
#define GH_PHO 3.55e-09f  // 光能利用效率 kg/J
#define GH_GAM 5.2e-05f  // CO2 补偿点 kg/m³
#define GH_MIX_V 0.002f  // 相邻分区的换气系数 m/s
#define GH_HEAT 220.0f  // 最大加热功率 W/m²
#define GH_FAN 0.0075f  // 风机最大通风量 m/s
#define GH_WINDOW 0.03f  // 侧窗最大通风量 m/s
#define GH_SHADE 0.5f  // 遮阳网的遮光率
#define GH_MIST 7e-05f  // 最大喷雾量 kg/(m²·s)
#define GH_PAR 1.35f  // 1 W/m² 室外太阳辐射对应的室内光量子通量密度 µmol/(m²·s)
#define GH_LAMP 150.0f  // 补光灯的光量子通量密度 µmol/(m²·s)
#define GH_LAMP_W 60.0f  // 补光灯功率 W/m²
#define GH_LIGHT_SET 15.0f  // 日累计光照目标 mol/m²
#define GH_WORTH 12.0f  // 作物多吸收 1 kg CO2 的价值与 CO2 价格之比

static const float GH_F_EV[GH_Z] = {0.9f, 1.1f, 1.0f, 0.95f};  // 蒸腾的分区系数，各分区作物量不同
static const float GH_F_U[GH_Z] = {1.15f, 1.0f, 1.0f, 1.15f};  // 散热的分区系数，两端分区散热较大
static const float GH_F_LEAK[GH_Z] = {6.0f, 1.0f, 1.0f, 1.0f};  // 漏风的分区系数，1 区靠门、漏风较大
static const float GH_ZONE_X[GH_Z] = {6.0f, 18.0f, 30.0f, 42.0f};  // 测点至充电点的距离 m

// 三个 PI 回路的增益和积分时间，由阶跃试验与 SIMC 公式整定
#define GH_KP_T 0.207121025f  // 温度
#define GH_TI_T 2640.0f
#define GH_KP_RH 0.0239340013f  // 湿度
#define GH_TI_RH 900.0f
#define GH_KP_C 0.0038626558f  // CO2
#define GH_TI_C 2640.0f

// 校准滤波器的参数
#define GH_R 0.1f  // 小车单次测量的噪声方差
#define GH_Q 0.00125f  // 偏差每分钟的过程噪声方差
#define GH_QA 1.73611111e-08f  // 模型系数每分钟的过程噪声方差
#define GH_RM 30.0f  // 模型误差方差的下限
#define GH_SD 0.15f  // 模型系数初始误差的标准差
#define GH_TH 1.2f  // 派车阈值：湿度偏差估计的方差
#define GH_GATE 5.0f  // 现场测量与原估计之差超过标准差的该倍数时，以本次测量为准
#define GH_LIMIT 2.5f  // 突变阈值的下限 %RH
#define GH_TIMES 4.0f  // 突变阈值与残差日常跳变标准差之比
