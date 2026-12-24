"""把大棚、传感器、控制器、小车连起来，一分钟一步往前算。"""
import numpy as np
from params import *
from house import House, hs, ppm, weather
from sensors import Sensors
from controller import Controller
from car import FIX, Model

KEEP = 'RH T C soil light heat fan co2 lamp mist shade drip window err errC read x'.split()


def run(seeds, days=14, skip=2, summer=False, fix='none', faults=True, keep=False, wide=1.0, day_err=0.0, lag=0.0,
        control=Controller, car_kw=None, **ctl_kw):
    """跑 len(seeds) 次互相独立的仿真，返回每次仿真的各项指标。

    fix       核对办法：FIX 里的名字，或者一个继承 Car 的类。car_kw 传给它，比如 dict(th=1.0)
    faults    传感器会不会读偏，会不会有人开门、洒水
    skip      前几天不计入指标
    wide      真大棚的参数偏离模型的倍数，1 是蒸腾 ±20%、散热 ±10%、风机 ±15%
    day_err、lag  见 House，只在压力测试里用
    control   控制器的类，ctl_kw 传给它
    keep      True 时把每一步也记下来，放在 r['log']
    """
    S, n, sh = len(seeds), days * DAY, (len(seeds), Z)
    R, row = [np.random.default_rng(s) for s in seeds], np.arange(S)

    def U(a, b, *k):                                                     # 每次仿真各抽一组随机数
        return np.stack([r.uniform(a, b, k or None) for r in R])

    # ---- 抽随机数：先后顺序不能变，否则同一个种子会得到不同的结果 ----
    To, Ho, G = weather(R, n, summer)
    f_ev, f_u = F_EV * U(1 - .2 * wide, 1 + .2 * wide, Z), F_U * U(1 - .1 * wide, 1 + .1 * wide, Z)
    blow = U(1 - .15 * wide, 1 + .15 * wide, 1)
    noise = np.stack([r.standard_normal((n, 4, Z)) for r in R], 2)
    fault = dict(b0=U(-1, 1, Z), b_end=U(-6, 6, Z), t0=U(1, 3, Z), dur=U(2, 5, Z), c_end=U(-150, 150, Z), jz=U(0, Z).astype(int),
                 jt=(U(min(5, days / 2), days - 1.5) * DAY).astype(int), jump=5 * np.sign(U(-1, 1)))
    dz, door = U(0, Z).astype(int), (U(skip, days - 1) * DAY).astype(int)            # 某一区门开 1 小时
    sz, splash = U(0, Z).astype(int), (U(skip, days - 1) * DAY).astype(int)          # 某一区有人洒水 20 分钟
    own = U(-1, 1, 2) * [0.5, 30]                                        # 小车自己的传感器也有一点偏

    house = House(sh, f_ev, f_u, blow, summer, day_err, lag)
    sensors = Sensors(noise, fault if faults else None)
    ctl, model = control(sh, **ctl_kw), Model(house.H)
    fixer = (FIX[fix] if isinstance(fix, str) else fix)(sh, own, **(car_kw or {}))
    diff, quiet, u, before = np.zeros((3, 2, S, Z)), np.zeros(sh, int), None, None
    good, delay, switches = np.zeros(S, int), np.full(S, np.nan), np.zeros(S)
    log = {k: np.zeros((n, S) if k == 'x' else (n, S, Z), np.float32) for k in KEEP} if keep else None
    m = {k: np.zeros(sh) for k in 'heat lamp co2 grow drip mist over cold hot err errC sunC dark'.split()}
    sunny, dry, wet, peak = np.zeros(S), np.full(sh, np.inf), np.full(sh, -np.inf), np.full(sh, -np.inf)

    for i in range(n):
        g, to, o = G[i][:, None], To[i][:, None], Ho[i][:, None]
        # 1 传感器读数
        s = sensors.read(i, house)
        diff[i % 3] = s['y'] - s['rh'], s['yC'] - s['C']
        # 2 模型往前算一步，和读数比；15 分钟内突然变化就报警
        if u is not None:
            model.advance(s['yT'], u, o)
        jump = model.compare(i, s['y'], s['yT'])
        alarm = (np.abs(jump) > 2.5) & (i > quiet) & (i > 60) & fixer.alarms
        quiet[alarm] = i + 45
        # 3 修正读数
        fixer.step(i, diff, noise[i, [0, 2]] * np.array([0.25, 10])[:, None, None], alarm, jump, model)
        err = s['bias'] - fixer.b
        good = np.where(np.abs(err[0][row, fault['jz']]) < 1.5, good + 1, 0)         # 连续 10 分钟误差小于 1.5 算改正
        new = faults & np.isnan(delay) & (good >= 10) & (i >= fault['jt'] + 11)
        delay[new] = (i - 9 - fault['jt'])[new]
        # 4 控制 8 种设备
        u = ctl.step(i, s['yT'], s['y'] - fixer.b[0], s['yC'] - fixer.b[1], s['soil'], g, to, o)
        if before is not None:
            switches += (u['heat'] != before[0]).sum(1) + (u['fan'] != before[1]).sum(1)
        before = u['heat'], u['fan']
        # 5 大棚往前走一分钟
        more, wetter = np.zeros(sh), np.zeros(sh)
        if faults:
            more[row, dz] = 4e-3 * ((i >= door) & (i < door + 60))
            wetter[row, sz] = 2.5e-5 * ((i >= splash) & (i < splash + 20))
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
        m['cold'] += T < T_LIMIT - 0.3
        m['hot'] += T > T_HOT
        m['err'] += np.abs(err[0])
        m['errC'] += np.abs(err[1])
        m['sunC'] += C * (g > 40)
        sunny += G[i] > 40
        dry, wet, peak = np.minimum(dry, soil), np.maximum(wet, soil), np.maximum(peak, T)
        if i % DAY == DAY - 2:
            m['dark'] += ctl.light < LIGHT_SET - 0.2

    N = n - skip * DAY
    a = {k: v.mean(1) / N for k, v in m.items()}                         # 对时间和 4 个区平均
    r = dict(heat=a['heat'] * HEAT * 0.024, lamp=a['lamp'] * LAMP_W * 0.024,          # 加热、补光 kWh/m2/天
             co2=a['co2'] * CO2_MAX * 86400e3, grow=a['grow'] * 86400e3,              # 补 CO2、长出的干物质 g/m2/天
             water=a['drip'] * DRIP * 86400, mist=a['mist'] * 24,                     # 浇水 mm/天，喷雾 小时/天
             ppm=m['sunC'].sum(1) / (sunny * Z), dark=m['dark'].mean(1) / (days - skip) * 100,     # 白天 CO2；光照不够的天数 %
             dry=dry.min(1), wet=wet.max(1), peak=peak.max(1), outside=To[skip * DAY:].max(0),
             over=a['over'] * 100, worst=(m['over'] / N).max(1) * 100, cold=a['cold'] * 100, hot=a['hot'] * 24,
             err=a['err'], errC=a['errC'], visits=fixer.visits / days, dist=fixer.dist / days, delay=delay,
             switches=switches / (n * Z / 60))
    if keep:
        r['log'], r['out'], r['fault'] = log, dict(To=To, Ho=Ho, G=G), fault
    return r
