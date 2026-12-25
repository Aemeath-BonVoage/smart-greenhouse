"""控制器：根据校正后的读数控制 8 种设备。加热和风机采用前馈 + PI，CO2 补给采用 PI，其余设备按阈值规则控制。"""
import numpy as np
from params import *
from house import hs, rise, ppm, climate


def tune_pi(T0=16.0, RH0=84.0, To=4.0, rh_out=0.8, G=300.0, tc=600.0, delay=60.0):
    """由阶跃响应辨识增益和时间常数，按 SIMC 规则整定三个 PI 控制器，并计算温度与湿度回路的相对增益。tc、delay 即整定公式中的 τc、L"""
    one = np.ones(1)
    kw = dict(f_ev=one, f_u=one, f_leak=one)
    Ho, H0, X0 = rh_out * hs(To), RH0 / 100 * hs(T0), 800 / ppm(1, T0)
    v0 = CEV * (hs(T0) - H0) / (H0 - Ho) - LEAK                          # 工作点的通风量、加热功率和 CO2 补给量
    q0 = (CQV * v0 + CAO) * (T0 - To) - CRAD * G
    zero = dict(shade=0, mist=0, lamp=0)
    c0 = -climate(T0 * one, H0 * one, X0 * one, dict(zero, vent=v0, heat=q0, co2=0), G, To, Ho, **kw)[2][0] * CH

    def step(dq=0, dv=0, dc=0):
        T, H, X, out = T0 * one, H0 * one, X0 * one, []
        u = dict(zero, heat=q0 + dq * HEAT, vent=v0 + dv * FAN, co2=c0 + dc * CO2_MAX)
        for _ in range(2400):                                            # 20 h，步长 30 s
            a, b, c = climate(T, H, X, u, G, To, Ho, **kw)[:3]
            T, H, X = T + 30 * a, H + 30 * b, X + 30 * c
            out.append((T[0] - T0, 100 * H[0] / hs(T[0]) - RH0, ppm(X[0], T[0]) - 800))
        return np.array(out)

    A, B, C = step(dq=0.1) / 0.1, step(dv=0.05) / 0.05, step(dc=0.1) / 0.1     # 归一化为控制量由 0 变为 1 时的响应

    def fit(y):
        K = np.abs(y).max()
        tau = 30 * (1 + np.argmax(np.abs(y) > 0.632 * K))
        return K, tau, tau / (K * (tc + delay)), min(tau, 4 * (tc + delay))
    rga = 1 / (1 - B[-1, 0] * A[-1, 1] / (A[-1, 0] * B[-1, 1]))
    return dict(温度=fit(A[:, 0]), 湿度=fit(B[:, 1]), CO2=fit(C[:, 2]), 相对增益=rga)


class PI:
    """带抗积分饱和的 PI 控制器，输出限幅为 0～1"""
    def __init__(self, Kp, Ti, shape):
        self.Kp, self.Ti, self.I = Kp, Ti, np.zeros(shape)

    def step(self, e, known=0.0):
        """e：控制误差；known：前馈控制量，由温室模型计算"""
        u = self.Kp * e + self.I + known
        ok = ((u < 1) | (e < 0)) & ((u > 0) | (e > 0))                   # 输出饱和时停止向饱和方向积分
        self.I = np.clip(self.I + DT * self.Kp / self.Ti * e * ok, -1, 1)
        return np.clip(u, 0, 1)


def hold(on, start, stop):
    """带回差的开关控制：满足 start 时开启，满足 stop 时关闭，均不满足时保持原状态"""
    return (on | start) & ~stop


class Controller:
    """smart：为 True 时加热和风机采用前馈 + PI、CO2 补给采用 PI，否则均采用带回差的阈值开关。
    known：是否使用前馈。室外气象和设备状态均为已知量，由温室模型计算所需出力，PI 仅补偿剩余误差。
    ramp：风机前馈是否计入温度变化率。补光灯关闭后气温下降，饱和水汽浓度随之降低，风机需提前增大开度"""
    def __init__(self, shape, smart=True, target=(16.1, 84.0), known=True, ramp=True, co2=None, off=()):
        t = tune_pi()
        self.pi = [PI(*t[k][2:], shape) for k in ('温度', '湿度', 'CO2')]
        self.on = {k: np.zeros(shape, bool) for k in ('heat', 'fan', 'co2', 'shade', 'mist', 'lamp', 'drip')}
        self.smart, self.target, self.known, self.ramp, self.co2, self.off = smart, target, known, ramp, co2, off
        self.last = 0.0, 0.0                                             # 上一分钟的加热、风机开度
        self.light = np.zeros(shape)                                     # 当日累计光照 mol/m²

    def best_co2(self, T, air, light):
        """CO2 设定值 ppm，使作物增加吸收的价值与补给成本之差最大：随光照增强而升高，随通风量增大而降低"""
        k = np.maximum(1e-4, (-5.11e-6 * T + 2.3e-4) * T - 6.29e-4)
        X = GAM + PHO * light / k * (np.sqrt(k * (WORTH - 1) / air) - 1)
        return np.clip(ppm(X, T), 400, 1000)

    def climate_loop(self, i, T, RH, fan, window, sun, To, Ho):
        """加热与风机控制回路，返回开度 (heat, fan)，范围 0～1。更换控制方法时仅需重写本函数"""
        s, (T_set, RH_set) = self.on, self.target
        if not self.smart:
            s['heat'] = hold(s['heat'], T < 16, T > 17)
            s['fan'] = hold(s['fan'], (RH > 84) | (T > 28), (RH < 83) & (T < 26))
            return s['heat'] * 1.0, s['fan'] * 1.0

        def lose(f):                                                     # 单位室内外温差的散热量 W/(m²·K)
            return CAO * F_U + CQV * (FAN * f + WINDOW * window + (F_LEAK - 1) * LEAK)
        heat, was = self.last
        free = LAMP_W * s['lamp'] + CRAD * sun                           # 补光灯与太阳辐射提供的热量 W/m²
        dT = self.ramp * (HEAT * heat + free - lose(was) * (T - To)) / CQ            # 由模型计算的温度变化率 K/s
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
        light = sun + LAMP / PAR * s['lamp']                             # 补光折算为等效室外太阳辐射 W/m²
        self.light += PAR * light * DT / 1e6
        s['lamp'] = hold(s['lamp'], T < 24.5, T > 25.5) & (15 <= hour < 23) & (self.light < LIGHT_SET)           # 15～23 时光照未达目标时补光，气温过高时关闭
        s['drip'] = hold(s['drip'], soil < 70, soil > 80)
        s['shade'] = hold(s['shade'], (T > 32) & (G > 300), (T < 29) | (G < 150))    # 遮阳会降低光照，在降温措施中最后启用
        s['mist'] = hold(s['mist'], (T > 30) & (RH < 75) | (RH < 50), (RH > 85) | (T < 28) & (RH > 55))
        for k in self.off:                                               # 对比试验中停用的设备
            s[k] = np.zeros_like(s[k])
        fan, window = np.clip((T - 27) / 2, 0, 1), np.clip((T - 28) / 2, 0, 1)       # 高温时先开风机，再开侧窗
        heat, fan = self.climate_loop(i, T, RH, fan, window, sun, To, Ho)
        if self.smart:
            air = FAN * fan + WINDOW * window + F_LEAK * LEAK
            gas = self.pi[2].step((self.co2 or self.best_co2(T, air, light)) - C)
        else:
            s['co2'] = hold(s['co2'], C < 750, C > 850)
            gas = s['co2'] * 1.0
        gas = gas * (light > 40) * ('co2' not in self.off)               # 无光照时不补给 CO2
        return dict(heat=heat, fan=fan, window=window, co2=gas, **{k: s[k] * 1.0 for k in ('shade', 'mist', 'lamp', 'drip')})
