"""全部参数。大棚和作物的取自 van Henten 生菜温室模型，其余自己设定，出处见 docs/model.md。"""
import numpy as np

DT, DAY, Z = 60.0, 1440, 4                       # 控制周期 s，一天的步数，区数

# ---- 大棚和作物 ----
CQ, CQV, CAO, CRAD = 3.0e4, 1290.0, 6.1, 0.2     # 热容 J/(m2 K)，空气热容 J/(m3 K)，散热 W/(m2 K)，吸收日照的比例
CH, LEAK, CEV = 4.1, 7.5e-5, 3.6e-3              # 平均高度 m，漏风 m/s，蒸腾系数 m/s
PHO, GAM = 3.55e-9, 5.2e-5                       # 光合用光的效率 kg/J，CO2 降到这个浓度光合就停 kg/m3
RESP, GROW, LOSS = 4.87e-7, 0.544, 2.65e-7       # 呼吸放出 CO2 1/s，CO2 变成干物质的比例，干物质消耗 1/s

# ---- 设备 ----
DEV = 'heat fan window co2 shade mist lamp drip'.split()                         # 凡是 8 个数的数组都按这个顺序
HEAT, FAN, WINDOW = 220.0, 7.5e-3, 3.0e-2        # 最大加热 W/m2，风机和侧窗的最大通风 m3/(m2 s)
SHADE, MIST, LV = 0.5, 7.0e-5, 2.45e6            # 遮阳挡掉的光，喷雾 kg/(m2 s)，水蒸发吸热 J/kg
CO2_MAX, CO2_OUT = 3.0e-6, 7.5e-4                # 最大补 CO2 kg/(m2 s)，室外 CO2 kg/m3
PAR, LAMP, LAMP_W = 1.35, 150.0, 60.0            # 1 W/m2 日照合棚内多少 umol/(m2 s)，补光灯的光和耗电 W/m2
DRIP, SOIL, DRY = 3.0 / 3600, 45.0, 0.2          # 滴灌 mm/s，根区最多存水 mm，作物干重 kg/m2

# ---- 分区 ----
MIX_Q, MIX_V = 2.6, 2.0e-3                       # 相邻两区的换热 W/(m2 K)、换气 m/s
F_LEAK = np.array([6.0, 1.0, 1.0, 1.0])          # 1 区靠门，漏风多
F_U = np.array([1.15, 1.0, 1.0, 1.15])           # 两头散热多
F_EV = np.array([0.9, 1.1, 1.0, 0.95])           # 各区作物多少不同

# ---- 小车 ----
ZONE_X = np.array([6.0, 18.0, 30.0, 42.0])       # 测点在过道上的位置 m，充电点在 0
CAR_SPEED, STOP_MIN, EXTRA_MIN = 0.3, 3, 1       # 车速 m/s，每个点停 3 分钟，每趟另留 1 分钟避让和对准

# ---- 要求 ----
RH_LIMIT, T_LIMIT, T_HOT = 85.0, 16.0, 32.0      # 湿度上限，温度下限和上限
LIGHT_SET, WORTH = 15.0, 12.0                    # 每天的光照目标 mol/m2，作物多吸收 1 kg CO2 的价值是气价的几倍
