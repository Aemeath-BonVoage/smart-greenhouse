"""大棚：被控对象，仿真里的“真值”都从这里来。

每个区算四个量：温度 T、水汽浓度 H、CO2 浓度 X、土壤里的水 W。
数组第一维 S 是互相独立的仿真，第二维是 4 个区。湿度单位 %RH，水汽和 CO2 浓度单位 kg/m3。
"""
import numpy as np
from params import *


def hs(T):
    """饱和水汽浓度 kg/m3"""
    return 10998.0 / (8314.0 * (T + 273.15)) * np.exp(17.4 * T / (T + 239.0))


def rise(T):
    """温度每高 1 ℃，饱和水汽浓度增加的比例"""
    return 17.4 * 239 / (T + 239) ** 2 - 1 / (T + 273.15)


def ppm(X, T):
    """CO2 从 kg/m3 换算成 ppm"""
    return X * 8.314 * (T + 273.15) / (0.04401 * 101325) * 1e6


def climate(T, H, X, u, G, To, Ho, f_ev=F_EV, f_u=F_U, f_leak=F_LEAK):
    """热、水汽、CO2 三个平衡。u：各设备的实际出力。返回三个变化率，以及蒸腾和光合"""
    air = u['vent'] + f_leak * LEAK
    sun = G * (1 - SHADE * u['shade'])
    ev = CEV * f_ev * np.maximum(0, hs(T) - H)
    a = PHO * (sun + LAMP / PAR * u['lamp'])                             # 光决定的一半
    b = np.maximum(1e-9, (-5.11e-6 * T + 2.3e-4) * T - 6.29e-4) * np.maximum(0, X - GAM)     # 温度和 CO2 决定的一半
    ph = a * b / (a + b + 1e-15)
    dT = u['heat'] + LAMP_W * u['lamp'] + CRAD * sun - LV * u['mist'] - (CQV * (air - LEAK) + CAO * f_u) * (T - To)
    dH = ev + u['mist'] - air * (H - Ho)
    dX = u['co2'] - ph + RESP * DRY * 2 ** (T / 10 - 2.5) - air * (X - CO2_OUT)
    for d, y, k in (dT, T, MIX_Q), (dH, H, MIX_V), (dX, X, MIX_V):      # 相邻两区之间的交换
        e = k * np.diff(y, axis=-1)
        d[..., :-1] += e
        d[..., 1:] -= e
    return dT / CQ, dH / CH, dX / CH, ev, ph


def weather(rngs, n, summer=False):
    """合成天气，形状 (n, S)：室外温度、室外水汽浓度、日照"""
    h = (np.arange(n) * DT / 3600) % 24

    def wander(tau, sd):                                                 # 慢慢变化的随机量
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
    """真大棚。f_ev、f_u、blow 是它真实的蒸腾、散热、风机系数，每次仿真都不同，控制程序不知道。

    下面两项只在压力测试里用，也不告诉控制程序：
    day_err  蒸腾有光时多、没光时少的比例，用来模拟“模型的规律本身就不对”
    lag      加热的滞后 s
    """
    def __init__(self, shape, f_ev, f_u, blow, summer=False, day_err=0.0, lag=0.0):
        self.f_ev, self.f_u, self.blow, self.day_err, self.lag = f_ev, f_u, blow, day_err, lag
        self.T = np.full(shape, 28.0 if summer else 17.0)
        self.H, self.X, self.W = 0.8 * hs(self.T), np.full(shape, CO2_OUT), np.full(shape, 0.78 * SOIL)
        self.hot = np.zeros(shape)                                       # 加热的实际出力

    def advance(self, u, G, To, Ho, door, splash):
        """往前走一分钟，分两小步积分。door、splash：开门多出来的通风、洒水多出来的水汽。返回光合"""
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
