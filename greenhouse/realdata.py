"""以日光温室的实测数据检验联合校准。用法：python realdata.py，约 4 min，结果写入 results/realdata.json，并打印汇总。

数据：data/exp2020.csv（暖季，通风口常开）、data/exp2022.csv（冷季，夜间覆盖保温被），来源和许可见 data/README.md。
问题 A：简化的水汽平衡模型用于实际温室时的误差大小，以及误差是否逐日重复。
问题 B：在实测的湿度变化下，联合校准与按需校准的派车次数和误差对比。以实测湿度为真值，叠加与仿真相同的人为偏差。
数据隔离：模型的 3 个参数仅用一个季节拟合，在另一个季节检验，两个方向均进行；联合校准的参数沿用仿真中的取值，未针对本数据调整。
局限：该温室未配备加热器和风机，完全依靠自然通风；2022 年的开窗时刻多数与实际相差 15 min 以上；模型所含的项是在查看两季误差后确定的。
"""
import json
import time
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import least_squares
from params import *
from house import hs, ppm
from sensors import Sensors
from car import Model, NoFix, Car, JointCar
from sim import run
from experiments import TUNE, FRESH, ENVS, OUT, ci, save

DATA, NAME, WORKERS = Path(__file__).parent / 'data', 'realdata.json', 4
OTHER = {2020: 2022, 2022: 2020}                                         # 检验季节：拟合季节
STARTS = {2020: (0, 7, 14, 20), 2022: (0, 10, 20, 30)}                   # 每段 14 天，数值为起始日，自 0 点开始
PRIOR = np.array([CEV, 1.0e-2, 0.5])                                     # kE、kV、r 的先验值
METHODS = dict(need=(1, 2, 3, 4, 8), joint=(0.9, 1.2, 1.6, 2.5, 4))                    # 两种方法的派车阈值


# ---- 数据与模型 ----
def load(year):
    """读取一个季节的数据，自首个 0 点开始，线性插值到 1 min"""
    d = pd.read_csv(DATA / f'exp{year}.csv', parse_dates=['time'])
    d = d[d.time >= d.time[0].ceil('D')]
    t = np.arange(5 * (len(d) - 1) + 1) / 5
    m = {k: np.interp(t, np.arange(len(d)), d[k]) for k in d.columns[1:]}
    return dict(T=m['T'], RH=m['RH'], C=m['C'], To=m['To'], Ho=m['RHo'] / 100 * hs(m['To']), wind=m['wind'],
                blanket=m['blanket'] / 100, open=(m['roof'] + m['side']) / 200)


class SolarHouse(Model):
    """日光温室的水汽平衡模型。形式与 Model 相同，仅替换该温室特有的部分：

        CH dH/dt = k0 kE (饱和 - H) - (k1 kV 开度 (1 + 风速) + LEAK) (H - Ho) - KC max(0, H - 薄膜温度下的饱和浓度)

    拟合 3 个参数：
        kE  蒸腾和地面蒸发的系数 m/s，相当于 CEV，为水汽来源
        kV  通风口全开且无风时的通风量 m/s，相当于 FAN 和 WINDOW。该温室仅有自然通风，通风量随风速增大。
            开度取顶部和侧面的平均值：2020 年两处几乎始终开启，2022 年侧面几乎未开启，两季数据均无法区分各自的贡献
        r   未覆盖保温被时，薄膜与室内空气的温差占室内外温差的比例。冬季夜间通风口关闭，水汽主要经薄膜结露排出
    另有 2 个参数无法由数据确定，按经验取值：KC 为结露的传质系数 m/s；BLANKET 为覆盖保温被后上述温差减小的比例。
    曾尝试计入叶面积、太阳辐射、墙体和地面温度，拟合误差最多降低 1 %RH，因此未采用。
    """
    KC, BLANKET = 5e-3, 0.8

    def __init__(self, H, p):
        super().__init__(H)
        self.p = p

    def advance(self, yT, u, Ho):
        """采用隐式格式：通风口全开时每分钟可置换近半室内空气，参数稍有偏离，Model 的显式格式即会振荡"""
        (kE, kV, r), h, sat = self.p, DT / CH, hs(yT)
        a, c = self.k[:2] = np.maximum(self.k[:2], 0.05)                 # 校准可能使系数变为负值，不符合物理意义，因此设置下限
        film = hs(yT - r * (1 - self.BLANKET * u['blanket']) * (yT - u['To']))
        q, e, wet = kV * u['open'] * (1 + u['wind']), a * kE, self.KC * (self.H > film)
        v = c * q + LEAK
        d = 1 + h * (e + v + wet)
        self.H = (self.H + h * (e * sat + v * Ho + wet * film)) / d
        self.S[0] = (self.S[0] + h * kE * (sat - self.H)) / d
        self.S[1] = (self.S[1] - h * q * (self.H - Ho)) / d              # 第 3 个系数（光照调制）在此不使用，灵敏度恒为 0


class KnownSensor(JointCar):
    """用于问题 A：已知传感器无偏差，将偏差的方差置 0，仅校准模型系数"""
    Q = 0.0

    def __init__(self, shape):
        super().__init__(shape, np.zeros((shape[0], 2)), th=np.inf)
        self.C[0, 0] = 0


def follow(m, p, fixer=None):
    """模型遍历全部数据，返回每分钟的模型湿度 %RH，形状 (n, K)。p 形状 (3, K)，同时计算 K 组参数。

    给出 fixer 时，每 15 min 以真值校准一次系数 a、c。先记录当前分钟的结果再校准，不使用未来数据
    """
    p = np.asarray(p, float).reshape(3, -1, 1)
    sh, n = p.shape[1:], len(m['T'])
    model, out, quiet = SolarHouse(np.full(sh, m['RH'][0] / 100 * hs(m['T'][0])), p), np.empty((n, sh[0])), np.zeros(sh, bool)
    for i in range(n):
        T = np.full(sh, m['T'][i])
        if i:
            model.advance(T, {k: m[k][i] for k in ('open', 'wind', 'blanket', 'To')}, m['Ho'][i])
        out[i] = 100 * (model.H / hs(T))[:, 0]
        if fixer:
            model.compare(i, m['RH'][i], T)
            fixer.wait(quiet)
            fixer.watch(i, model)
    return out


def fit(m):
    """由一段数据拟合 kE、kV、r，使模型湿度最接近实测值。参数取对数，保证为正。

    附加弱先验（偏离先验值 e 倍，仅相当于 0.3 %RH）：数据无法确定的参数停留在先验值，例如 2020 年未使用保温被，无法确定 r
    """
    x0, d, J = np.log(PRIOR), 1e-3, {}

    def miss(x):                                                         # 同时计算误差及其对 3 个参数的导数，计算时间减少一半
        R = follow(m, np.exp(np.c_[x, x[:, None] + d * np.eye(3)])) / np.sqrt(len(m['RH']))
        J['now'] = np.r_[(R[:, 1:] - R[:, :1]) / d, 0.3 * np.eye(3)]
        return np.r_[R[:, 0] - m['RH'] / np.sqrt(len(R)), 0.3 * (x - x0)]
    return np.exp(least_squares(miss, x0, jac=lambda x: J['now'], xtol=1e-4, ftol=1e-5).x)


# ---- 问题 B：基于实测数据的回放 ----
def replay(m, p, cases, fix, th, days=14, skip=2):
    """每个 case 为（种子，起始日），对应一次独立的 days 天试验：同一温室内设 4 个相互独立的传感器，由一辆小车校准。

    偏差、噪声、报警和误差的计算与 sim.run 相同，仅将被控对象替换为实测数据；设备动作已包含在数据中，无需控制
    """
    S, n, sh = len(cases), days * DAY, (len(cases), Z)
    R, row, at = [np.random.default_rng(c) for c in cases], np.arange(S), np.array([d * DAY for _, d in cases])

    def U(a, b, *k):
        return np.stack([r.uniform(a, b, k or None) for r in R])
    noise = np.stack([r.standard_normal((n, 4, Z)) for r in R], 2)
    fault = dict(b0=U(-1, 1, Z), b_end=U(-6, 6, Z), t0=U(1, 3, Z), dur=U(2, 5, Z), c_end=U(-150, 150, Z), jz=U(0, Z).astype(int),
                 jt=(U(min(5, days / 2), days - 1.5) * DAY).astype(int), jump=5 * np.sign(U(-1, 1)))
    own = U(-1, 1, 2) * [0.5, 30]

    class Truth:                                                         # 代替 House，供 Sensors 读取
        W = 0.0
    now = {k: v[at + np.arange(n)[:, None]][..., None] for k, v in m.items()}              # 各次试验对应的数据段，形状 (n, S, 1)
    H, X = now['RH'] / 100 * hs(now['T']), now['C'] / ppm(1.0, now['T'])
    jitter = np.stack([r.standard_normal((n, 2, Z)) for r in R], 2) * np.array([0.25, 10])[:, None, None]
    house, sensors, model, fixer = Truth(), Sensors(noise, fault), SolarHouse(np.repeat(H[0], Z, 1), p), fix(sh, own, th=th)
    diff, good, delay = np.zeros((3, 2, S, Z)), np.zeros(S, int), np.full(S, np.nan)
    false, caught, err, before = np.zeros(S), np.zeros(S, bool), np.zeros(sh), 0
    for i in range(n):
        house.T, house.H, house.X = now['T'][i], H[i], X[i]
        s = sensors.read(i, house)
        diff[i % 3] = s['y'] - s['rh'], s['yC'] - s['C']
        if i:
            model.advance(s['yT'], {k: now[k][i] for k in ('open', 'wind', 'blanket', 'To')}, now['Ho'][i])
        ring, jump = model.compare(i, s['y'], s['yT'])
        if i == skip * DAY:
            before, false = fixer.visits.copy(), np.zeros(S)             # 前 skip 天为学习阶段，不计入指标
        fixer.step(i, diff, jitter[i], ring, jump, model)
        real = ring[row, fault['jz']] & (i >= fault['jt']) & (i < fault['jt'] + 15)        # 仅突变后 15 min 内、对应传感器的报警视为有效
        caught |= real
        false += ring.sum(1) - real
        e = s['bias'][0] - fixer.b[0]
        good = np.where(np.abs(e[row, fault['jz']]) < 1.5, good + 1, 0)
        new = np.isnan(delay) & (good >= 10) & (i >= fault['jt'] + 11)
        delay[new] = (i - 9 - fault['jt'])[new]
        if i >= skip * DAY:
            err += np.abs(e)
    return dict(visits=(fixer.visits - before) / (days - skip), err=(err / (n - skip * DAY)).mean(1), false=false / (days - skip), caught=caught, delay=delay)


# ---- 计算流程 ----
def read():
    f = OUT / NAME
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}


@lru_cache
def parameters(by):
    """以 by 季节拟合的 3 个参数，各进程均从结果文件读取"""
    return np.array(read()['fit'][str(by)])


def job(a):
    """一个季节、一种方法、一个阈值，共 48 次试验"""
    data, method, th, cases = a
    return replay(load(data), parameters(OTHER[data]), cases, dict(need=Car, joint=JointCar)[method], th)


def at(rows, v):
    """rows 为一条“派车次数—误差”曲线（同一方法，不同阈值）。返回日均校准 v 次时各次试验的误差，对次数的对数插值"""
    rows = sorted(rows, key=lambda r: np.mean(r['visits']))
    x = np.log([np.mean(r['visits']) for r in rows])
    if not x[0] <= np.log(v) <= x[-1]:
        return np.full(len(rows[0]['err']), np.nan)
    return np.array([np.interp(np.log(v), x, w) for w in np.eye(len(x))]) @ np.array([r['err'] for r in rows])


def same_trips(rows):
    """派车次数相同时，两种方法的误差之差。次数取两条曲线公共区间（对数坐标）的三等分点"""
    out = []
    for y in OTHER:
        curve = {k: [r for r in rows if r['data'] == y and r['method'] == k] for k in METHODS}
        n = [[np.log(np.mean(r['visits'])) for r in c] for c in curve.values()]
        lo, hi = max(map(min, n)), min(map(max, n))
        for v in np.exp([lo + (hi - lo) / 3, lo + (hi - lo) * 2 / 3]):
            a, b = (at(curve[k], v) for k in METHODS)
            out.append(dict(data=y, visits=float(v), need=float(a.mean()), joint=float(b.mean()), d=[float(x) for x in ci(b - a)]))
    return out


def stats(E):
    """E 的每列为一条误差序列（真值 - 模型，每分钟一个值）。rms、bias：均方根误差、平均误差；day：相邻两天同一时刻误差之差的标准差；
    same：误差的方差中，逐日在同一时刻重复出现的部分所占比例"""
    D = E[:len(E) // DAY * DAY].reshape(-1, DAY, E.shape[1])
    r = dict(rms=np.sqrt((E ** 2).mean()), bias=np.abs(E.mean(0)).mean(), day=(E[DAY:] - E[:-DAY]).std(), same=(D.mean(0).var(0) / D.var((0, 1))).mean())
    return {k: float(v) for k, v in r.items()}


def in_sim(env):
    """仿真中的相同指标：传感器无偏差，模型不校准，共 96 条序列。温度读数含 0.1 ℃ 的噪声，约合 0.5 %RH，已计入结果"""
    got = []

    class Probe(NoFix):
        def step(self, i, diff, noise, alarm, jump, model):
            got.append(model.resid[i % 15] - diff[i % 3, 0])             # （读数 - 模型）-（读数 - 真值）= 真值 - 模型
    run(TUNE, fix=Probe, faults=False, **ENVS[env])
    return dict(data='仿真，' + env, how='不校准', **stats(np.array(got).reshape(len(got), -1)))


def on_real(data):
    m, p = load(data), parameters(OTHER[data])
    return [dict(data=data, how=how, **stats(m['RH'][:, None] - follow(m, p, fixer))) for how, fixer in (('不校准', None), ('以真值在线校准', KnownSensor((1, 1))))]


def main():
    with Pool(WORKERS) as pool:
        P = pool.map(fit, [load(y) for y in OTHER])
        save(NAME, dict(fit={y: p.tolist() for y, p in zip(OTHER, P)}))  # 先行保存，供后续各进程读取
        for y, p in zip(OTHER, P):
            print(f'{y} 年拟合结果：kE {p[0]:.2e}，kV {p[1]:.2e}，r {p[2]:.2f}', flush=True)
        jobs = [(y, k, th, [(s, d) for s in part for d in STARTS[y]]) for y in OTHER for k, ths in METHODS.items() for th in ths for part in (FRESH[:12], FRESH[12:24])]
        real, sim, out = pool.map_async(on_real, OTHER, 1), pool.map_async(in_sim, ENVS, 1), pool.map(job, jobs, 1)
        model = [r for part in real.get() for r in part] + sim.get()
    rows = []
    for j in range(0, len(jobs), 2):
        r = {k: np.concatenate([out[j][k], out[j + 1][k]]).astype(float) for k in out[j]}
        rows.append(dict(zip(('data', 'method', 'th'), jobs[j][:3]), **{k: [None if np.isnan(x) else round(x, 4) for x in v.tolist()] for k, v in r.items()}))
    same = same_trips(rows)
    save(NAME, dict(read(), model=model, car=rows, same=same))
    for r in model:
        print(f"{r['data']} {r['how']}：均方根误差 {r['rms']:.2f} %RH，平均误差 {r['bias']:.2f} %RH，"
              f"相邻两天同一时刻误差之差的标准差 {r['day']:.2f} %RH，逐日重复部分占 {r['same']:.0%}")
    for r in rows:
        d = np.array(r['delay'], float)
        print(f"{r['data']} {r['method']:5s} 阈值 {r['th']:<3}：日均校准 {np.mean(r['visits']):.2f} 次，湿度偏差估计误差 {np.mean(r['err']):.3f} %RH，"
              f"日均误报 {np.mean(r['false']):.1f} 次，突变检出率 {np.mean(r['caught']):.0%}，"
              f"{np.nanmedian(d):.0f} min 内校正（中位数，未校正 {np.isnan(d).sum()}/{len(d)}）")
    for r in same:
        print(f"{r['data']} 日均校准 {r['visits']:.1f} 次：按需校准 {r['need']:.3f}，联合校准 {r['joint']:.3f}，"
              f"差值 {r['d'][0]:+.3f}（95% 置信区间 {r['d'][1]:+.3f}～{r['d'][2]:+.3f}）")


if __name__ == '__main__':
    t = time.time()
    main()
    print(f'用时 {time.time() - t:.0f} s')
