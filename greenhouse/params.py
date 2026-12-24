"""模型与控制参数。大棚和作物的主要参数取自 van Henten 生菜温室模型，其余为本项目设定；符号与出处见 docs/model.md。"""
import numpy as np

DT, DAY, Z = 60.0, 1440, 4                       # 控制周期 s，每天的步数，分区数

# ---- 大棚与作物 ----
CQ, CQV, CAO, CRAD = 3.0e4, 1290.0, 6.1, 0.2     # C_q 热容 J/(m²·K)，c_a 空气体积热容 J/(m³·K)，k 围护结构传热系数 W/(m²·K)，r 太阳辐射吸收比例
CH, LEAK, CEV = 4.1, 7.5e-5, 3.6e-3              # C_h 平均高度 m，l 漏风量 m/s，e 蒸腾系数 m/s
PHO, GAM = 3.55e-9, 5.2e-5                       # ε 光能利用效率 kg/J，Γ CO2 补偿点 kg/m³
RESP, GROW, LOSS = 4.87e-7, 0.544, 2.65e-7       # 呼吸释放 CO2 的系数 1/s，CO2 转化为干物质的比例，干物质消耗系数 1/s

# ---- 设备 ----
DEV = 'heat fan window co2 shade mist lamp drip'.split()                         # 长度为 8 的设备数组均按此顺序排列
HEAT, FAN, WINDOW = 220.0, 7.5e-3, 3.0e-2        # 最大加热功率 W/m²，风机、侧窗的最大通风量 m³/(m²·s)
SHADE, MIST, LV = 0.5, 7.0e-5, 2.45e6            # 遮光率，最大喷雾量 kg/(m²·s)，λ 水的汽化潜热 J/kg
CO2_MAX, CO2_OUT = 3.0e-6, 7.5e-4                # 最大 CO2 补给量 kg/(m²·s)，X_o 室外 CO2 浓度 kg/m³
PAR, LAMP, LAMP_W = 1.35, 150.0, 60.0            # 1 W/m² 室外太阳辐射对应的室内光量子通量密度 µmol/(m²·s)，补光灯的光量子通量密度 µmol/(m²·s)、功率 W/m²
DRIP, SOIL, DRY = 3.0 / 3600, 45.0, 0.2          # 最大滴灌强度 mm/s，根区最大储水量 mm，作物干重 kg/m²

# ---- 分区 ----
MIX_Q, MIX_V = 2.6, 2.0e-3                       # m_q 相邻分区的换热系数 W/(m²·K)，m_v 相邻分区的换气系数 m/s
F_LEAK = np.array([6.0, 1.0, 1.0, 1.0])          # 1 区靠门，漏风较大
F_U = np.array([1.15, 1.0, 1.0, 1.15])           # 两端分区散热较大
F_EV = np.array([0.9, 1.1, 1.0, 0.95])           # 各分区作物量不同

# ---- 巡检小车 ----
ZONE_X = np.array([6.0, 18.0, 30.0, 42.0])       # 各分区测点在过道上的位置 m，充电点位于 0
CAR_SPEED, STOP_MIN, EXTRA_MIN = 0.3, 3, 1       # 车速 m/s，单次测量时间 min，每次行程预留的避让与对准时间 min

# ---- 控制要求 ----
RH_LIMIT, T_LIMIT, T_HOT = 85.0, 16.0, 32.0      # 湿度上限 %，温度下限、上限 ℃
LIGHT_SET, WORTH = 15.0, 12.0                    # 日累计光照目标 mol/m²，n 作物多吸收 1 kg CO2 的价值与 CO2 价格之比
