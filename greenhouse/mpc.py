"""模型预测控制（MPC），用于与前馈 + PI 对比。用法：python mpc.py，结果写入 results/mpc.json，并打印汇总。

每 5 min 以控制器内置的标称模型预测未来 1 h，求解运行代价最小的加热和风机开度序列，仅执行第一步，下一周期重新求解。
温度、湿度要求为软约束，越限量按平方惩罚。模型未计入的热量和水汽由观测器每分钟估计一次，并计入预测，
作用相当于 PI 的积分环节。
"""
import time
from multiprocessing import Pool
import numpy as np
from params import *
from house import hs, rise, weather
from controller import Controller
from experiments import TUNE, FRESH, save
from sim import run

N, M = 12, 5                                         # 预测时域 12 步，每步 5 min
NEXT = np.eye(Z, k=1) + np.eye(Z, k=-1)              # 分区的邻接矩阵
SIDES = NEXT.sum(0)                                  # 各分区的相邻分区数
DIFF = np.kron(np.eye(2), np.eye(N) - np.eye(N, k=-1))                   # 开度增量：当前步减前一步
FLOOR = np.repeat([0, -np.inf], 2 * N)               # 前 2N 行为软约束，仅惩罚越限部分；后 2N 行为开度增量，正负均惩罚


def mul(A, x):
    return (A @ x[..., None])[..., 0]


def solve(c, A, e, floor, lo, x, tol=0.01):
    """批量求解 min c·x + Σ max(floor, A x + e)²，lo ≤ x ≤ 1。采用自适应重启的加速投影梯度法。
    每 50 次迭代检查一次收敛，未收敛的问题继续迭代，最多 1000 次"""
    shape = x.shape
    c, e, lo, x = (np.array(v).reshape(-1, v.shape[-1]) for v in (c, e, lo, x))
    A = A.reshape((-1,) + A.shape[-2:])
    L = 2 * np.abs(np.swapaxes(A, -1, -2) @ A).sum(-1)                   # 各变量步长的倒数，按 |AᵀA| 的行和取上界，保证收敛
    left = np.arange(len(x))
    for _ in range(20):
        ci, Ai, ei, li, Li, y = (v[left] for v in (c, A, e, lo, L, x))
        At, was, t = np.swapaxes(Ai, -1, -2), y, np.ones((len(left), 1))
        for _ in range(50):
            new = np.clip(y - (ci + 2 * mul(At, np.maximum(floor, mul(Ai, y) + ei))) / Li, li, 1)
            push = Li * (y - new)                    # 梯度映射，在最优点处为 0
            t = np.where((push * (new - was)).sum(-1, keepdims=True) > 0, 1, t)
            t1 = (1 + np.sqrt(1 + 4 * t * t)) / 2
            y, was, t = new + (t - 1) / t1 * (new - was), new, t1
        x[left] = new
        left = left[np.abs(push).max(-1) > tol]
        if not len(left):
            break
    return x.reshape(shape)


def model(dt, T, H, qd, md, heat, fan, window, mist, sun, lamp, To, Ho):
    """标称模型推进 dt 秒。期间开度和气象不变，因此直接采用指数形式的解析解。
    qd、md：模型未计入的热量 W/m² 和水汽 kg/(m²·s)。
    返回新的温度、水汽浓度及其导数：温度对（原温度、加热、风机），水汽对（原水汽、平均温度、风机）"""
    air = FAN * fan + WINDOW * window + F_LEAK * LEAK
    out = CQV * (air - LEAK) + CAO * F_U
    k, w = out + MIX_Q * SIDES, CEV * F_EV + air + MIX_V * SIDES
    a, b = np.exp(-k * dt / CQ), np.exp(-w * dt / CH)
    end = (HEAT * heat + LAMP_W * lamp + CRAD * sun - LV * MIST * mist + out * To + MIX_Q * T @ NEXT + qd) / k               # 输入保持不变时的稳态值
    T1 = end + (T - end) * a
    mid = (T + T1) / 2
    sat = hs(mid)
    end = (CEV * F_EV * sat + MIST * mist + air * Ho + MIX_V * H @ NEXT + md) / w
    H1 = end + (H - end) * b
    p, q = (1 - a) / k, (1 - b) / w
    return T1, H1, (a, HEAT * p, -CQV * FAN * (mid - To) * p), (b, CEV * F_EV * sat * rise(mid) * q, -FAN * ((H + H1) / 2 - Ho) * q)


class MPC(Controller):
    """future：未来气象的真实值 (To, Ho, G)，形状均为 (n, S)；未给出时假设气象不变。
    以下四个权重的单位为“加热全开 5 min”，各次仿真可分别取值：
    cold、wet   温度低于设定值 1 ℃、湿度高于设定值 1 % 的惩罚，按平方计
    wind        风机全开 5 min 的代价。取较小的正值，避免不必要的通风
    calm        开度变化的惩罚
    tau 为观测器的时间常数 s，与 PI 整定的闭环时间常数取值相同。"""
    def __init__(self, shape, future=None, cold=3.0, wet=0.1, wind=0.02, calm=0.3, tau=600.0, **kw):
        super().__init__(shape, **kw)
        self.future = future
        self.cold, self.wet, self.wind, self.calm = (np.broadcast_to(np.asarray(v, float), shape[:1])[:, None, None] for v in (cold, wet, wind, calm))
        p = np.exp(-DT / tau)
        self.gain = 1 - p * p, (1 - p) ** 2          # 观测器的两个极点均配置在 p
        self.past, self.qd, self.md = None, np.zeros(shape), np.zeros(shape)
        self.plan = np.zeros(shape + (2 * N,))       # 前 N 个为加热，后 N 个为风机

    def watch(self, T, RH):
        """观测器：模型递推 1 min 后以读数修正，偏差部分计入 qd、md"""
        if self.past is None:
            self.T, self.H = T.copy(), RH / 100 * hs(T)
            return
        self.T, self.H = model(DT, self.T, self.H, self.qd, self.md, *self.past)[:2]
        a, b = self.gain
        e = T - self.T
        self.T, self.qd = self.T + a * e, self.qd + b * CQ / DT * e
        e = RH / 100 * hs(self.T) - self.H
        self.H, self.md = self.H + a * e, self.md + b * CH / DT * e

    def ahead(self, i, sun, To, Ho):
        """未来 1 h 的太阳辐射、补光、室外温度和水汽浓度，每 5 min 取平均。补光灯按既定规则启停，可预先推算"""
        t, sh = np.arange(i, i + N * M), self.T.shape
        if self.future:
            To, Ho, g = (f[np.minimum(t, len(f) - 1)][..., None] for f in self.future)
            sun = g * (1 - SHADE * self.on['shade'])
        hour = (t % DAY / 60)[:, None, None]
        on = (hour >= 15) & (hour < 23) & ('lamp' not in self.off)
        more = PAR * DT / 1e6 * (sun + LAMP / PAR * np.roll(on, 1, 0)) * (t > i)[:, None, None]
        lamp = on & (self.light + np.cumsum(more, 0) < LIGHT_SET) & (self.T < np.where(self.on['lamp'], 25.5, 24.5))
        return [np.broadcast_to(v, (N * M,) + sh).reshape((N, M) + sh).mean(1) for v in (sun, lamp, To, Ho)]

    def predict(self, x, window, sky):
        """按开度序列 x 预测。返回各步末的温度、湿度，形状 (S, Z, N)，及其对 2N 个开度的导数，形状 (S, Z, N, 2N)"""
        T, H, out = self.T, self.H, []
        dT, dH = np.zeros((2, 2 * N) + T.shape)
        for k in range(N):
            T, H, gT, gH = model(M * DT, T, H, self.qd, self.md, x[..., k], x[..., N + k], window, self.on['mist'], *(v[k] for v in sky))
            old, dT = dT, gT[0] * dT
            dT[k], dT[N + k] = gT[1], gT[2]
            dH = gH[0] * dH + gH[1] * (old + dT) / 2
            dH[N + k] += gH[2]
            sat = hs(T)
            out.append((T, 100 * H / sat, dT, 100 / sat * (dH - H * rise(T) * dT)))
        T, RH, dT, dR = (np.stack(v) for v in zip(*out))
        return np.moveaxis(T, 0, -1), np.moveaxis(RH, 0, -1), np.moveaxis(dT, (0, 1), (-2, -1)), np.moveaxis(dR, (0, 1), (-2, -1))

    def optimize(self, i, fan, window, sun, To, Ho):
        """在上一周期的开度序列附近线性化，写成 solve 的形式。fan 为高温通风规则给出的风机开度下限"""
        x = self.plan[..., np.r_[1:N, N - 1, N + 1:2 * N, 2 * N - 1]]                    # 上一周期的开度序列前移一步
        T, RH, dT, dR = self.predict(x, window, self.ahead(i, sun, To, Ho))
        now = np.zeros_like(x)
        if self.past is not None:
            now[..., 0], now[..., N] = self.past[:2]
        a, b, d = np.sqrt(self.cold), np.sqrt(self.wet), np.sqrt(self.calm)
        A = np.concatenate([-a[..., None] * dT, b[..., None] * dR, np.broadcast_to(d[..., None] * DIFF, dT.shape[:2] + DIFF.shape)], -2)
        e = np.concatenate([a * (self.target[0] - T + mul(dT, x)), b * (RH - self.target[1] - mul(dR, x)), -d * now], -1)
        c, lo = np.ones_like(x), np.zeros_like(x)
        c[..., N:], lo[..., N:] = self.wind, fan[..., None]
        return solve(c, A, e, FLOOR, lo, np.maximum(x, lo))

    def climate_loop(self, i, T, RH, fan, window, sun, To, Ho):
        self.watch(T, RH)
        if i % M == 0:
            self.plan = self.optimize(i, fan, window, sun, To, Ho)
        heat, fan = self.plan[..., 0], np.maximum(fan, self.plan[..., N])
        self.past = heat, fan, window, self.on['mist'], sun, self.on['lamp'], To, Ho
        return heat, fan


# ---- 对比试验 ----
SEEDS = FRESH[:24]
ENVS = {'标称工况': {}, '模型误差加倍': dict(wide=2.0), '加热滞后 10 分钟': dict(lag=600.0)}
LEVEL = 84.0, 84.5, 85.0, 85.3                       # 湿度设定值 %。越接近上限 85 % 能耗越低，也越容易超限；两种方法取相同的值，保证对比公平

NOTE = dict(
    method='PI：前馈 + PI，本项目采用；原 PI：风机前馈未计入温度变化率；MPC：模型预测控制',
    sky='预测所用的气象：“真实天气”为未来气象的真实值，“天气不变”为假设气象保持当前值', RH_set='湿度设定值 %',
    heat='加热能耗 kWh/(m²·d)', over='湿度超限时间占比 %', worst='最差分区的湿度超限时间占比 %', cold='低温时间占比 %',
    co2='CO2 补给量 g/(m²·d)', grow='干物质增量 g/(m²·d)',
    move_heat='加热开度每小时的累计变化量，1 相当于由全关至全开', move_fan='风机开度每小时的累计变化量，定义同 move_heat',
    T='加热期间的平均温度 ℃', RH='加热期间的平均湿度 %', top='最高湿度 %', after='补光灯关闭后 2 h 内的湿度超限时间，占总时间的 %',
    ms='一座大棚（4 个分区）加热和风机开度的单次计算时间 ms：[第 0、5、10… min，其余各分钟]')


def forecast(seeds, days=14):
    """返回与 run 相同的气象序列：气象是每次仿真最先抽取的随机量，种子相同则气象相同"""
    return weather([np.random.default_rng(s) for s in seeds], days * DAY)


def measure(r, skip=2):
    """计算各次仿真的指标，含义见 NOTE"""
    h, f, T, RH, lamp = (r['log'][k][skip * DAY:] for k in ('heat', 'fan', 'T', 'RH', 'lamp'))
    move = lambda u: 60 * np.abs(np.diff(u, axis=0)).mean((0, 2))
    on = (h > 0.02) / (h > 0.02).sum((0, 2), keepdims=True)
    i = np.arange(len(h))[:, None, None]
    off = np.maximum.accumulate(np.where((lamp == 0) & (np.roll(lamp, 1, 0) > 0) & (i > 0), i, -DAY))                  # 最近一次关闭补光灯的时刻
    return dict({k: r[k] for k in ('heat', 'over', 'worst', 'cold', 'co2', 'grow')}, move_heat=move(h), move_fan=move(f),
                T=(T * on).sum((0, 2)), RH=(RH * on).sum((0, 2)), top=RH.max((0, 2)), after=100 * ((RH > RH_LIMIT + 0.5) & (i - off < 120)).mean((0, 2)))


def job(a):
    env, method, sky, RH_set = a
    kw = {'PI': {}, '原 PI': dict(ramp=False), 'MPC': dict(control=MPC, future=forecast(SEEDS) if sky == '真实天气' else None)}[method]
    m = measure(run(SEEDS, faults=False, keep=True, target=(16.1, RH_set), **kw, **ENVS[env]))
    return dict(env=env, method=method, sky=sky, RH_set=RH_set, **{k: np.round(np.asarray(v, float), 5).tolist() for k, v in m.items()})


def clock():
    """一座大棚（4 个分区）加热和风机开度的单次计算时间 ms，取中位数"""
    ms = {}
    for name, cls in dict(PI=Controller, MPC=MPC).items():
        took = []

        class Timed(cls):
            def climate_loop(self, *a):
                t = time.perf_counter()
                u = super().climate_loop(*a)
                took.append(1000 * (time.perf_counter() - t))
                return u
        run(TUNE[:1], days=3, skip=1, faults=False, control=Timed)
        ms[name] = [float(np.median(took[::M])), float(np.median([v for i, v in enumerate(took) if i % M]))]
    return ms


if __name__ == '__main__':
    t, ms = time.time(), clock()
    jobs = [(e, *k) for e in ENVS for k in [('原 PI', '', 84.0), *(('PI', '', s) for s in LEVEL), *(('MPC', '真实天气', s) for s in LEVEL), ('MPC', '天气不变', 84.0)]]
    with Pool(4) as p:
        rows = []
        for r in p.imap(job, jobs):
            rows.append(r)
            a = {k: np.mean(v) for k, v in r.items() if isinstance(v, list)}
            print(f"{r['env']} {r['method']}{r['sky']} 湿度设定 {r['RH_set']:g}：加热 {a['heat']:.4f}，"
                  f"超限 {a['over']:.2f}%（最差分区 {a['worst']:.2f}%，最高湿度 {a['top']:.1f}%），低温 {a['cold']:.2f}%，"
                  f"每小时开度变化：加热 {a['move_heat']:.2f}、风机 {a['move_fan']:.2f}，加热期间平均 {a['T']:.2f} ℃、{a['RH']:.2f}%", flush=True)
    save('mpc.json', dict(note=NOTE, ms=ms, rows=rows))
    print('单次计算时间 ms（第 0、5、10… min，其余各分钟）：', ms)
    print(f'用时 {time.time() - t:.0f} s')
