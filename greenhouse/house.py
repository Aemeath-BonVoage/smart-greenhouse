"""被控对象：分区温室的动态模型，仿真中的真值均由此产生。

每个分区有 4 个状态：温度 T、水汽浓度 H、CO2 浓度 X 和土壤含水量 W。
数组第一维 S 为相互独立的仿真，第二维 Z 为 4 个分区。相对湿度的单位为 %RH，水汽和 CO2 浓度的单位为 kg/m³。
"""
import numpy as np
from params import *


def hs(T):
    """饱和水汽浓度 Hs，kg/m³"""
    return 10998.0 / (8314.0 * (T + 273.15)) * np.exp(17.4 * T / (T + 239.0))


def rise(T):
    """饱和水汽浓度随温度的相对变化率 (dHs/dT) / Hs，1/℃"""
    return 17.4 * 239 / (T + 239) ** 2 - 1 / (T + 273.15)


def ppm(X, T):
    """CO2 浓度由 kg/m³ 换算为 ppm"""
    return X * 8.314 * (T + 273.15) / (0.04401 * 101325) * 1e6


def climate(T, H, X, u, G, To, Ho, f_ev=F_EV, f_u=F_U, f_leak=F_LEAK):
    """热量、水汽和 CO2 的平衡方程。u：各设备的实际出力。返回三个状态的变化率、蒸腾速率和光合速率"""
    air = u['vent'] + f_leak * LEAK
    sun = G * (1 - SHADE * u['shade'])
    ev = CEV * f_ev * np.maximum(0, hs(T) - H)
    a = PHO * (sun + LAMP / PAR * u['lamp'])                             # 光照限制项 εI
    b = np.maximum(1e-9, (-5.11e-6 * T + 2.3e-4) * T - 6.29e-4) * np.maximum(0, X - GAM)     # CO2 限制项 σ(X - Γ)，σ 与温度有关
    ph = a * b / (a + b + 1e-15)
    dT = u['heat'] + LAMP_W * u['lamp'] + CRAD * sun - LV * u['mist'] - (CQV * (air - LEAK) + CAO * f_u) * (T - To)
    dH = ev + u['mist'] - air * (H - Ho)
    dX = u['co2'] - ph + RESP * DRY * 2 ** (T / 10 - 2.5) - air * (X - CO2_OUT)
    for d, y, k in (dT, T, MIX_Q), (dH, H, MIX_V), (dX, X, MIX_V):      # 相邻分区间的交换
        e = k * np.diff(y, axis=-1)
        d[..., :-1] += e
        d[..., 1:] -= e
    return dT / CQ, dH / CH, dX / CH, ev, ph


def weather(rngs, n, summer=False):
    """生成随机气象序列，形状 (n, S)：室外温度、室外水汽浓度、太阳辐射"""
    h = (np.arange(n) * DT / 3600) % 24

    def wander(tau, sd):                                                 # 一阶马尔可夫随机过程：相关时间 tau（s），标准差 sd
        a = np.exp(-DT / tau)
        e = np.stack([r.standard_normal(n + 1) for r in rngs], 1) * sd
        x, s = np.empty((n, len(rngs))), e[0]
        for i in range(n):
            s = a * s + np.sqrt(1 - a * a) * e[i + 1]
            x[i] = s
        return x

    mean, swing, peak, rise, set_ = (28, 5, 900, 5, 19) if summer else (7, 4.5, 650, 6.5, 18)
    day = np.sin(2 * np.pi * (h - 9) / 24)[:, None]
    To = mean + swing * day + wander(2 * 86400, 2.5) + wander(3600, 0.3)
    up = (h > rise) & (h < set_)
    sun = np.where(up, peak * np.sin(np.pi * (h - rise) / (set_ - rise)), 0)[:, None]
    G = sun * (0.15 + 0.85 / (1 + np.exp(-(wander(86400, 1.0) + wander(1800, 0.6)))))
    rh_out = np.clip((0.72 - 0.15 * day if summer else 0.78 - 0.10 * day) + wander(86400, 0.08), 0.35, 0.98)
    return To, rh_out * hs(To), G


class House:
    """被控对象。f_ev、f_u、blow 为实际的蒸腾、散热和风机系数，各次仿真取值不同，对控制器未知。

    以下两项仅用于鲁棒性试验，对控制器同样未知：
    day_err  蒸腾系数在有光照时增大、无光照时减小的比例，用于模拟模型结构失配
    lag      加热滞后的时间常数 s
    """
    def __init__(self, shape, f_ev, f_u, blow, summer=False, day_err=0.0, lag=0.0):
        self.f_ev, self.f_u, self.blow, self.day_err, self.lag = f_ev, f_u, blow, day_err, lag
        self.T = np.full(shape, 28.0 if summer else 17.0)
        self.H, self.X, self.W = 0.8 * hs(self.T), np.full(shape, CO2_OUT), np.full(shape, 0.78 * SOIL)
        self.hot = np.zeros(shape)                                       # 加热的实际出力，0～1

    def advance(self, u, G, To, Ho, door, splash):
        """推进 1 min，分两步积分。door、splash：开门附加的通风量、洒水附加的水汽量。返回光合速率"""
        self.hot = self.hot + (u['heat'] - self.hot) * min(1.0, DT / self.lag) if self.lag else u['heat']
        real = dict(heat=HEAT * self.hot, vent=(FAN * u['fan'] + WINDOW * u['window']) * self.blow + door,
                    co2=CO2_MAX * u['co2'], mist=MIST * u['mist'] + splash, shade=u['shade'], lamp=u['lamp'])
        light = G * (1 - SHADE * u['shade']) + LAMP / PAR * u['lamp']
        f_ev = self.f_ev * (1 + self.day_err * (2 * np.minimum(1, light / 250) - 1))
        for _ in range(2):
            a, b, c, ev, ph = climate(self.T, self.H, self.X, real, G, To, Ho, f_ev, self.f_u)
            self.T, self.X = self.T + a * DT / 2, self.X + c * DT / 2
            self.H = np.minimum(self.H + b * DT / 2, hs(self.T))
            self.W = np.minimum(self.W + (DRIP * u['drip'] - ev) * DT / 2, SOIL)
        return ph
