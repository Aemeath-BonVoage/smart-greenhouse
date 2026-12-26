"""闭环仿真：连接被控对象、传感器、控制器和巡检小车，步长 1 min。"""
import numpy as np
from params import *
from house import House, hs, ppm, weather
from sensors import Sensors
from controller import Controller
from car import FIX, Model

KEEP = 'RH T C soil light heat fan co2 lamp mist shade drip window err errC read x'.split()


def draw(seeds, days, skip=2, summer=False, wide=1.0):
    """为每次仿真抽取一组随机量：气象、被控对象系数、传感器噪声与偏差、开门与洒水扰动、小车测量误差。
    相同种子须得到相同的随机量，因此抽取顺序不可改变，新增项只能追加在末尾"""
    n, R = days * DAY, [np.random.default_rng(s) for s in seeds]

    def U(a, b, *k):
        return np.stack([r.uniform(a, b, k or None) for r in R])
    d = dict(zip(('To', 'Ho', 'G'), weather(R, n, summer)))
    d['house'] = dict(f_ev=F_EV * U(1 - .2 * wide, 1 + .2 * wide, Z), f_u=F_U * U(1 - .1 * wide, 1 + .1 * wide, Z), blow=U(1 - .15 * wide, 1 + .15 * wide, 1))
    d['noise'] = np.stack([r.standard_normal((n, 4, Z)) for r in R], 2)
    d['fault'] = dict(b0=U(-1, 1, Z), b_end=U(-6, 6, Z), t0=U(1, 3, Z), dur=U(2, 5, Z), c_end=U(-150, 150, Z), jz=U(0, Z).astype(int),
                      jt=(U(min(5, days / 2), days - 1.5) * DAY).astype(int), jump=5 * np.sign(U(-1, 1)))
    d['door'] = U(0, Z).astype(int), (U(skip, days - 1) * DAY).astype(int)           # 开门扰动，持续 1 h：分区，起始时刻
    d['splash'] = U(0, Z).astype(int), (U(skip, days - 1) * DAY).astype(int)         # 洒水扰动，持续 20 min：分区，起始时刻
    d['own'] = U(-1, 1, 2) * [0.5, 30]                                   # 小车传感器的固定偏差：湿度 %RH，CO2 ppm
    d['jitter'] = np.stack([r.standard_normal((n, 2, Z)) for r in R], 2) * np.array([0.25, 10])[:, None, None]     # 小车的量测噪声
    d['daily'] = U(0, Z, days).astype(int), ((np.arange(days) * 24 + U(7, 18, days)) * 60).astype(int)              # 每日开门扰动：分区，起始时刻；run 的 doors 大于 0 时采用
    return d


def run(seeds, days=14, skip=2, summer=False, fix='none', faults=True, keep=False, wide=1.0, day_err=0.0, lag=0.0, drift=1.0, doors=0,
        control=Controller, car_kw=None, **ctl_kw):
    """计算 len(seeds) 次相互独立的仿真，返回各次仿真的指标。

    fix       校准方法：FIX 中的名称，或校准方法类；car_kw 为其参数，例如 dict(th=1.0)
    faults    是否包含传感器偏差以及开门、洒水扰动
    skip      起始若干天不计入指标
    wide      被控对象参数偏离模型的倍数，1 对应蒸腾 ±20 %、散热 ±10 %、风机 ±15 %
    day_err、lag  见 House，仅用于鲁棒性试验
    drift     传感器漂移速度相对设定值的倍数：漂移幅度的设定值不变，持续时间取 1/drift 倍；小于 1 时，仿真结束时漂移可能尚未完成
    doors     另加每日开门扰动，每天 1 次，取值为每次的时长 min，0 表示不加
    control   控制器类，ctl_kw 为其参数
    keep      为 True 时逐步记录，存于 r['log']
    """
    S, n, sh, row = len(seeds), days * DAY, (len(seeds), Z), np.arange(len(seeds))
    d = draw(seeds, days, skip, summer, wide)
    To, Ho, G, fault, (dz, door), (sz, splash) = (d[k] for k in ('To', 'Ho', 'G', 'fault', 'door', 'splash'))
    fault['dur'], (each, at) = fault['dur'] / drift, d['daily']
    start, stop = fault['t0'] * DAY, (fault['t0'] + fault['dur']) * DAY             # 漂移过程的起止时刻

    house = House(sh, **d['house'], summer=summer, day_err=day_err, lag=lag)
    sensors = Sensors(d['noise'], fault if faults else None)
    ctl, model = control(sh, **ctl_kw), None
    fixer = (FIX[fix] if isinstance(fix, str) else fix)(sh, d['own'], **(car_kw or {}))
    diff, u, before, trips = np.zeros((3, 2, S, Z)), None, None, np.zeros((3, S))
    good, delay, switches = np.zeros(S, int), np.full(S, np.nan), np.zeros(S)
    log = {k: np.zeros((n, S) if k == 'x' else (n, S, Z), np.float32) for k in KEEP} if keep else None
    m = {k: np.zeros(sh) for k in 'heat lamp co2 grow drip mist over strict cold hot err off errC sunC dark moving errM'.split()}
    sunny, dry, wet, peak = np.zeros(S), np.full(sh, np.inf), np.full(sh, -np.inf), np.full(sh, -np.inf)

    for i in range(n):
        g, to, o = G[i][:, None], To[i][:, None], Ho[i][:, None]
        # 1 读取传感器
        s = sensors.read(i, house)
        diff[i % 3] = s['y'] - s['rh'], s['yC'] - s['C']
        # 2 模型递推一步并与读数比较，残差发生突变时报警
        if u is None:
            model = Model(s['y'] / 100 * hs(s['yT']))
        else:
            model.advance(s['yT'], u, g, o)
        alarm, jump = model.compare(i, s['y'], s['yT'])
        # 3 更新偏差估计
        if i == skip * DAY:
            trips = np.array([fixer.visits, fixer.dist, fixer.rings])
        fixer.step(i, diff, d['jitter'][i], alarm, jump, model)
        err = s['bias'] - fixer.b
        good = np.where(np.abs(err[0][row, fault['jz']]) < 1.5, good + 1, 0)         # 估计误差连续 10 min 小于 1.5 %RH 视为校正完成
        new = faults & np.isnan(delay) & (good >= 10) & (i >= fault['jt'] + 11)
        delay[new] = (i - 9 - fault['jt'])[new]
        # 4 计算 8 种设备的开度
        u = ctl.step(i, s['yT'], s['y'] - fixer.b[0], s['yC'] - fixer.b[1], s['soil'], g, to, o)
        if before is not None:
            switches += (u['heat'] != before[0]).sum(1) + (u['fan'] != before[1]).sum(1)
        before = u['heat'], u['fan']
        # 5 被控对象推进 1 min
        more, wetter = np.zeros(sh), np.zeros(sh)
        if faults:
            more[row, dz] = 4e-3 * ((i >= door) & (i < door + 60))
            wetter[row, sz] = 2.5e-5 * ((i >= splash) & (i < splash + 20))
            if doors:
                z, t = each[:, i // DAY], at[:, i // DAY]
                more[row, z] = np.maximum(more[row, z], 4e-3 * ((i >= t) & (i < t + doors)))
        ph = house.advance(u, g, to, o, more, wetter)
        # 6 记录
        T, RH, C, soil = house.T, 100 * house.H / hs(house.T), ppm(house.X, house.T), 100 * house.W / SOIL
        if keep:
            for k, v in dict(u, RH=RH, T=T, C=C, soil=soil, light=ctl.light, err=err[0], errC=err[1], read=s['y'],
                             x=getattr(fixer, 'x', 0)).items():
                log[k][i] = v
        if i < skip * DAY:
            continue
        for k in ('heat', 'lamp', 'co2', 'drip', 'mist'):
            m[k] += u[k]
        m['grow'] += GROW * ph - LOSS * DRY * 2 ** (T / 10 - 2.5)
        m['over'] += RH > RH_LIMIT + 0.5
        m['strict'] += RH > RH_LIMIT
        m['cold'] += T < T_LIMIT - 0.3
        m['hot'] += T > T_HOT
        m['err'] += np.abs(err[0])
        m['off'] += err[0]
        m['errC'] += np.abs(err[1])
        moving = faults & (i >= start) & (i < stop)
        m['moving'] += moving
        m['errM'] += np.abs(err[0]) * moving
        m['sunC'] += C * (g > 40)
        sunny += G[i] > 40
        dry, wet, peak = np.minimum(dry, soil), np.maximum(wet, soil), np.maximum(peak, T)
        if i % DAY == DAY - 2:
            m['dark'] += ctl.light < LIGHT_SET - 0.2

    N = n - skip * DAY
    a = {k: v.mean(1) / N for k, v in m.items()}                         # 对时间和 4 个分区取平均
    r = dict(heat=a['heat'] * HEAT * 0.024, lamp=a['lamp'] * LAMP_W * 0.024,          # 加热、补光能耗 kWh/(m²·d)
             co2=a['co2'] * CO2_MAX * 86400e3, grow=a['grow'] * 86400e3,              # CO2 补给量、干物质增量 g/(m²·d)
             water=a['drip'] * DRIP * 86400, mist=a['mist'] * 24,                     # 灌水量 mm/d，喷雾时间 h/d
             ppm=m['sunC'].sum(1) / (sunny * Z), dark=m['dark'].mean(1) / (days - skip) * 100,     # 白天的 CO2 浓度 ppm；光照未达标的天数占比 %
             dry=dry.min(1), wet=wet.max(1), peak=peak.max(1), outside=To[skip * DAY:].max(0),
             over=a['over'] * 100, worst=(m['over'] / N).max(1) * 100, strict=a['strict'] * 100,            # 高于上限 0.5 %RH、高于上限的时间占比 %
             cold=a['cold'] * 100, hot=a['hot'] * 24,
             err=a['err'], off=a['off'], errC=a['errC'], delay=delay,                 # 偏差估计的平均绝对误差 err、平均误差 off；突变校正时间 min
             visits=(fixer.visits - trips[0]) / (days - skip), dist=(fixer.dist - trips[1]) / (days - skip),            # 日均校准次数、行驶距离 m
             rings=(fixer.rings - trips[2]) / (days - skip),             # 其中由突变报警触发的日均校准次数
             first=trips[0],                                             # 前 skip 天的校准次数
             moving=a['moving'] * 100, errM=m['errM'].sum(1) / np.maximum(m['moving'].sum(1), 1),       # 漂移过程的时间占比 %，以及该过程中的 err
             switches=switches / (n * Z / 60))
    if keep:
        r['log'], r['out'], r['fault'] = log, dict(To=To, Ho=Ho, G=G), fault
    return r
