"""控制器：按修正后的读数控制 8 种设备。加热、风机、CO2 用“前馈 + PI”，其余按规则开关。"""
import numpy as np
from params import *
from house import hs, rise, ppm, climate


def tune_pi(T0=16.0, RH0=84.0, To=4.0, rh_out=0.8, G=300.0, tc=600.0, delay=60.0):
    """阶跃试验求增益和时间常数，再用 SIMC 公式算三个 PI；顺便算温度和湿度两个回路的相对增益"""
    one = np.ones(1)
    kw = dict(f_ev=one, f_u=one, f_leak=one)
    Ho, H0, X0 = rh_out * hs(To), RH0 / 100 * hs(T0), 800 / ppm(1, T0)
    v0 = CEV * (hs(T0) - H0) / (H0 - Ho) - LEAK                          # 工作点上的通风、加热和补 CO2
    q0 = (CQV * v0 + CAO) * (T0 - To) - CRAD * G
    zero = dict(shade=0, mist=0, lamp=0)
    c0 = -climate(T0 * one, H0 * one, X0 * one, dict(zero, vent=v0, heat=q0, co2=0), G, To, Ho, **kw)[2][0] * CH

    def step(dq=0, dv=0, dc=0):
        T, H, X, out = T0 * one, H0 * one, X0 * one, []
        u = dict(zero, heat=q0 + dq * HEAT, vent=v0 + dv * FAN, co2=c0 + dc * CO2_MAX)
        for _ in range(2400):                                            # 20 小时，每步 30 s
            a, b, c = climate(T, H, X, u, G, To, Ho, **kw)[:3]
            T, H, X = T + 30 * a, H + 30 * b, X + 30 * c
            out.append((T[0] - T0, 100 * H[0] / hs(T[0]) - RH0, ppm(X[0], T[0]) - 800))
        return np.array(out)

    A, B, C = step(dq=0.1) / 0.1, step(dv=0.05) / 0.05, step(dc=0.1) / 0.1     # 折算成输出从 0 到 1 引起的变化

    def fit(y):
        K = np.abs(y).max()
        tau = 30 * (1 + np.argmax(np.abs(y) > 0.632 * K))
        return K, tau, tau / (K * (tc + delay)), min(tau, 4 * (tc + delay))
    rga = 1 / (1 - B[-1, 0] * A[-1, 1] / (A[-1, 0] * B[-1, 1]))
    return dict(温度=fit(A[:, 0]), 湿度=fit(B[:, 1]), CO2=fit(C[:, 2]), 相对增益=rga)


class PI:
    """带抗积分饱和的 PI，输出 0~1"""
    def __init__(self, Kp, Ti, shape):
        self.Kp, self.Ti, self.I = Kp, Ti, np.zeros(shape)

    def step(self, e, known=0.0):
        """known：前馈，按模型先算出的大概出力"""
        u = self.Kp * e + self.I + known
        ok = ((u < 1) | (e < 0)) & ((u > 0) | (e > 0))                   # 输出顶到头时，不再往同一方向积分
        self.I = np.clip(self.I + DT * self.Kp / self.Ti * e * ok, -1, 1)
        return np.clip(u, 0, 1)


def hold(on, start, stop):
    """带回差的开关：满足 start 就开，满足 stop 就关，都不满足就保持原样"""
    return (on | start) & ~stop


class Controller:
    """smart：加热、风机、CO2 用“前馈 + PI”，否则用阈值开关。
    室外天气和自己开了哪些设备都是已知的，先按模型算出大概要多少，PI 只补剩下的差。
    ramp：风机的前馈把“温度正在变”也算进去。补光灯一关，温度往下掉，空气装得下的水汽变少，风机要提前开大"""
    def __init__(self, shape, smart=True, target=(16.1, 84.0), known=True, ramp=True, co2=None, off=()):
        t = tune_pi()
        self.pi = [PI(*t[k][2:], shape) for k in ('温度', '湿度', 'CO2')]
        self.on = {k: np.zeros(shape, bool) for k in ('heat', 'fan', 'co2', 'shade', 'mist', 'lamp', 'drip')}
        self.smart, self.target, self.known, self.ramp, self.co2, self.off = smart, target, known, ramp, co2, off
        self.last = 0.0, 0.0                                             # 上一分钟的加热和风机
        self.light = np.zeros(shape)                                     # 今天累计的光照 mol/m2

    def best_co2(self, T, air, light):
        """此刻最划算的 CO2 设定 ppm：光越强越高，通风越大越低"""
        k = np.maximum(1e-4, (-5.11e-6 * T + 2.3e-4) * T - 6.29e-4)
        X = GAM + PHO * light / k * (np.sqrt(k * (WORTH - 1) / air) - 1)
        return np.clip(ppm(X, T), 400, 1000)

    def climate_loop(self, i, T, RH, fan, window, sun, To, Ho):
        """加热和风机两个回路，返回 (heat, fan)，都是 0~1。想换别的控制方法，重写这一个函数就行"""
        s, (T_set, RH_set) = self.on, self.target
        if not self.smart:
            s['heat'] = hold(s['heat'], T < 16, T > 17)
            s['fan'] = hold(s['fan'], (RH > 84) | (T > 28), (RH < 83) & (T < 26))
            return s['heat'] * 1.0, s['fan'] * 1.0

        def lose(f):                                                     # 棚内外每差 1 ℃ 散多少热
            return CAO * F_U + CQV * (FAN * f + WINDOW * window + (F_LEAK - 1) * LEAK)
        heat, was = self.last
        free = LAMP_W * s['lamp'] + CRAD * sun                           # 不用加热器也有的热
        dT = self.ramp * (HEAT * heat + free - lose(was) * (T - To)) / CQ            # 按模型，温度正在以多快的速度变
        H_set = RH_set / 100 * hs(T)
        need_v = (CEV * F_EV * (hs(T) - H_set) - CH * H_set * rise(T) * dT) / np.maximum(H_set - Ho, 3e-4) - F_LEAK * LEAK
        fan = np.maximum(fan, self.pi[1].step(RH - RH_set, self.known * np.clip(need_v / FAN, 0, 1)))
        self.last = self.pi[0].step(T_set - T, self.known * (lose(fan) * (T_set - To) - free) / HEAT), fan
        return self.last

    def step(self, i, T, RH, C, soil, G, To, Ho):
        s, hour = self.on, i % DAY / 60
        if i % DAY == 0:
            self.light[:] = 0
        sun = G * (1 - SHADE * s['shade'])
        light = sun + LAMP / PAR * s['lamp']                             # 补光折算成室外日照
        self.light += PAR * light * DT / 1e6
        s['lamp'] = hold(s['lamp'], T < 24.5, T > 25.5) & (15 <= hour < 23) & (self.light < LIGHT_SET)           # 傍晚看够不够，不够就补；天热不开
        s['drip'] = hold(s['drip'], soil < 70, soil > 80)
        s['shade'] = hold(s['shade'], (T > 32) & (G > 300), (T < 29) | (G < 150))    # 最后才用，会挡光
        s['mist'] = hold(s['mist'], (T > 30) & (RH < 75) | (RH < 50), (RH > 85) | (T < 28) & (RH > 55))
        for k in self.off:                                               # 对比试验里去掉的设备
            s[k] = np.zeros_like(s[k])
        fan, window = np.clip((T - 27) / 2, 0, 1), np.clip((T - 28) / 2, 0, 1)       # 太热：先开风机，再开侧窗
        heat, fan = self.climate_loop(i, T, RH, fan, window, sun, To, Ho)
        if self.smart:
            air = FAN * fan + WINDOW * window + F_LEAK * LEAK
            gas = self.pi[2].step((self.co2 or self.best_co2(T, air, light)) - C)
        else:
            s['co2'] = hold(s['co2'], C < 750, C > 850)
            gas = s['co2'] * 1.0
        gas = gas * (light > 40) * ('co2' not in self.off)               # 没光不补 CO2
        return dict(heat=heat, fan=fan, window=window, co2=gas, **{k: s[k] * 1.0 for k in ('shade', 'mist', 'lamp', 'drip')})
