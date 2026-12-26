"""对比试验：结果写入 results/*.json，并打印汇总。

    python experiments.py main    各控制方案的能耗、湿度超限与作物生长对比，约 2 min
    python experiments.py innov   三种校准方法的正式对比，约 25 min
    python experiments.py ablate  联合校准的消融试验，约 10 min
    python experiments.py extra   派车阈值相同、不派车、漂移变慢和每日开门时的补充对照，约 3 min

三组仿真的种子互不重复：
    MAIN   控制方案对比
    TUNE   参数选取
    FRESH  校准方法的正式对比，未参与参数选取
"""
import json
import re
import sys
import time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from car import FIX, Car, JointCar
from controller import tune_pi
from hurst import HurstCar
from sim import run

OUT = Path(__file__).parent / 'results'
MAIN, TUNE, FRESH = range(100, 124), range(300, 324), range(1000, 1096)
WORKERS, PART = 5, 48                                                    # 最大进程数；每个任务计算的仿真次数

OK, HOT = dict(faults=False), dict(faults=False, summer=True, days=8)          # 无传感器偏差和开门、洒水扰动；HOT 为夏季工况
CASES = {
    '无偏差，阈值开关': dict(OK, smart=False),
    '无偏差，前馈 + PI': OK,
    '无偏差，前馈未计温度变化': dict(OK, ramp=False),
    '有偏差，不校正': {},
    '有偏差，仅模型校正': dict(fix='model'),
    '有偏差，每 12 h 定时校准': dict(fix='round'),
    '有偏差，按需校准': dict(fix='need'),
    '有偏差，联合校准': dict(fix='joint'),
    '有偏差，不校正，设定值降至 78.5 %': dict(target=(16.1, 78.5)),
    '有偏差，联合校准，设定值降至 83.5 %': dict(fix='joint', target=(16.1, 83.5)),
    '冬季，无前馈': dict(OK, known=False),
    '冬季，CO2 固定 800 ppm': dict(OK, co2=800.0),
    '冬季，不补光': dict(OK, off=('lamp',)),
    '冬季，不补光、不补 CO2': dict(OK, off=('lamp', 'co2')),
    '夏季，仅通风': dict(HOT, off=('mist', 'shade')),
    '夏季，通风 + 喷雾': dict(HOT, off=('shade',)),
    '夏季，通风 + 喷雾 + 遮阳': HOT,
}

# 被控对象与控制器模型的失配程度，后三种用于鲁棒性试验
ENVS = {'标称工况': {}, '模型误差加倍': dict(wide=2.0), '误差加倍，蒸腾规律失配': dict(wide=2.0, day_err=0.2),
        '误差加倍，蒸腾规律反向失配': dict(wide=2.0, day_err=-0.2)}
# 校准方法及其派车阈值：hurst 为各分区的平均校准间隔 h，其余为偏差估计的误差方差
METHODS = {'need': [1.0, 2.0, 3.0, 4.0], 'hurst': [11, 24, 50, 75], 'joint': [0.9, 1.2, 1.6, 2.5]}


# ---- 联合校准的消融试验 ----
class NoTeach(JointCar):
    """现场测量仅校准传感器，不用于校准模型"""
    def learn(self, k, z, m, model):
        C = self.C[:, :, k, z]
        both, left = C[0, 1:].copy(), self.R / (C[0, 0] + self.R)
        C[0, 1:] = C[1:, 0] = 0                                          # 将偏差与系数的互协方差置零，使现场测量不影响系数
        super().learn(k, z, m, model)
        C[0, 1:] = C[1:, 0] = both * left


class NoModelFix(JointCar):
    """模型系数保持标称值，模型仅用于监测读数"""
    QA, SD = 0.0, 0.0


class NoLight(JointCar):
    """模型不含蒸腾的光照调制项"""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.C[3, 3] = 0

    def wait(self, alarm):
        super().wait(alarm)
        self.C[3, 3] = 0


class NoWatch(JointCar):
    """两次现场测量之间不使用模型信息"""
    def watch(self, i, model):
        pass


class AlwaysTrust(JointCar):
    """不随新息波动调整模型权重：每次更新前将剩余方差清零"""
    def watch(self, i, model):
        self.var[:] = 0
        super().watch(i, model)


CUT = {'完整方法': JointCar, '现场测量不校准模型': NoTeach, '模型不校准': NoModelFix, '不含光照调制项': NoLight, '两次测量之间不用模型': NoWatch, '噪声方差不自适应': AlwaysTrust}


# ---- 补充对照 ----
class NoTrip(JointCar):
    """不派车，仅以日常读数联合估计偏差与模型系数；突变报警时按突变量修正，与“仅模型校正”相同"""
    def step(self, i, diff, noise, alarm, jump, model):
        self.b[0][alarm] += jump[alarm]
        self.wait(np.zeros_like(alarm))
        self.watch(i, model)


class SlowCar(Car):
    """按需校准，偏差的过程噪声方差取 1/5，用于漂移速度取 1/5 的工况"""
    Q = Car.Q / 5


class SlowJoint(JointCar):
    """联合校准，偏差的过程噪声方差取 1/5，用于漂移速度取 1/5 的工况"""
    Q = Car.Q / 5


EXTRA = {'不校正': {}, '按需校准': dict(fix='need'), '联合校准': dict(fix='joint'), '联合校准，派车阈值与按需校准相同': dict(fix='joint', car_kw=dict(th=1.0)),
         '联合估计，不派车': dict(fix=NoTrip),
         '漂移速度取 1/5，过程噪声不变，按需校准': dict(fix='need', drift=0.2), '漂移速度取 1/5，过程噪声不变，联合校准': dict(fix='joint', drift=0.2),
         '漂移速度和过程噪声方差均取 1/5，按需校准': dict(fix=SlowCar, drift=0.2), '漂移速度和过程噪声方差均取 1/5，联合校准': dict(fix=SlowJoint, drift=0.2),
         **{f'每天开门 {t} min，{name}': dict(fix=fix, doors=t) for t in (10, 60) for name, fix in (('按需校准', 'need'), ('联合校准', 'joint'))}}


# ---- 批量仿真 ----
def save(name, data):
    """保存为 JSON，每个数组占一行，便于通过 git 差异定位改动"""
    OUT.mkdir(exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    (OUT / name).write_text(re.sub(r'\[[^][{}"]*]', lambda m: ' '.join(m[0].split()), text), encoding='utf-8', newline='\n')


def plain(r, digits=5):
    """转换为可存为 JSON 的格式，保留 digits 位有效数字；NaN（例如偏差突变未校正）存为 null"""
    return {k: [None if np.isnan(x) else float(f'{x:.{digits}g}') for x in np.asarray(v, float)] for k, v in r.items()}


def job_main(name):
    return name, plain(run(MAIN, **CASES[name]))


KEYS = 'visits first dist over worst err off errC heat delay'.split()          # 各指标的含义见 sim.run 末尾


def job_sweep(a):
    """计算一种工况、一种方法、一个阈值在一组种子上的指标"""
    env, method, th, seeds = a
    fix = HurstCar if method == 'hurst' else CUT.get(method) or FIX[method]
    r = run(seeds, fix=fix, car_kw=dict(th=th), **ENVS[env])
    return plain({k: r[k] for k in KEYS})


def job_extra(a):
    name, seeds = a
    r = run(seeds, **EXTRA[name])
    return plain({k: r[k] for k in (*KEYS, 'strict', 'rings', 'moving', 'errM')})


def sweep(rows, seeds):
    """rows：[(工况, 方法, 阈值)…]。按相同顺序返回结果，每项包含全部种子的指标"""
    parts = [list(seeds)[j:j + PART] for j in range(0, len(seeds), PART)]
    with Pool(WORKERS, maxtasksperchild=4) as p:
        got = p.map(job_sweep, [(*r, s) for r in rows for s in parts], chunksize=1)
    n = len(parts)
    return [dict(env=e, method=m, th=th, **{k: sum((g[k] for g in got[j * n:(j + 1) * n]), []) for k in KEYS}) for j, (e, m, th) in enumerate(rows)]


def ci(d):
    """均值及其 95 % 置信区间，以单次仿真为单位进行自助法重抽样"""
    d = np.asarray(d, float)
    i = np.random.default_rng(0).integers(0, len(d), (4000, len(d)))
    return d.mean(), *np.percentile(d[i].mean(1), (2.5, 97.5))


def show(rows):
    """打印各行指标，并与同一工况的第一行按种子配对求差"""
    first = {}
    for r in rows:
        if r['env'] not in first:
            first[r['env']] = r
            print('==', r['env'])
        a, base = {k: np.array(r[k], float) for k in KEYS}, first[r['env']]
        d = a['delay']
        text = '' if r is base else '；与首行相比：' + '，'.join('{} {:+.3f}（{:+.3f}～{:+.3f}）'.format(name, *ci(a[k] - np.array(base[k], float)))
                                                         for k, name in (('err', '偏差估计误差'), ('over', '超限'), ('heat', '加热')))
        print(f"  {r['method']} 阈值 {r['th']:g}：日均校准 {a['visits'].mean():.2f} 次（前 2 天共 {a['first'].mean():.1f} 次），"
              f"日均行驶 {a['dist'].mean():.0f} m，湿度偏差估计误差 {a['err'].mean():.3f} %RH（带符号均值 {a['off'].mean():+.2f}），"
              f"超限 {a['over'].mean():.2f}%（最差分区平均 {a['worst'].mean():.2f}%，单次最大 {a['worst'].max():.0f}%），"
              f"CO2 偏差估计误差 {a['errC'].mean():.0f} ppm，加热 {a['heat'].mean():.4f}，"
              f"偏差突变后 {np.nanmedian(d):.0f} min 内校正（中位数，未校正 {np.isnan(d).sum()} 次）{text}")


def main():
    print('PI 整定结果（增益，时间常数，Kp，Ti）：', {k: np.round(v, 4).tolist() for k, v in tune_pi().items()})
    with Pool(WORKERS) as p:
        V = dict(p.imap(job_main, CASES))
    save('main.json', V)
    V = {c: {k: np.array(v, float) for k, v in r.items()} for c, r in V.items()}
    for k, r in V.items():
        a = {x: np.nanmean(y) for x, y in r.items() if not np.isnan(y).all()}
        if k.startswith('夏季'):
            print(f"{k}：最高温度 {a['peak']:.1f} ℃（室外 {a['outside']:.1f} ℃），日均超过 32 ℃ 的时间 {a['hot']:.1f} h，干物质增量 {a['grow']:.1f} g")
            continue
        late = np.isnan(r['delay']).sum() > 12
        fixed = '多数未校正' if late else f"偏差突变后 {np.median(np.nan_to_num(r['delay'], nan=1e9)):.0f} min 内校正（中位数）"
        print(f"{k}：加热 {a['heat']:.3f}，超限 {a['over']:.2f}%（最差分区 {a['worst']:.2f}%），低温 {a['cold']:.1f}%，CO2 补给 {a['co2']:.0f} g，"
              f"白天 CO2 {a['ppm']:.0f} ppm，干物质增量 {a['grow']:.1f} g，光照未达标天数占 {a['dark']:.0f}%，灌水 {a['water']:.2f} mm，"
              f"土壤水分 {a['dry']:.0f}～{a['wet']:.0f}%"
              + (f"；湿度偏差估计误差 {a['err']:.2f} %RH，CO2 偏差估计误差 {a['errC']:.0f} ppm，"
                 f"前 2 天校准 {a['first']:.1f} 次，此后日均 {a['visits']:.1f} 次，{fixed}" if k.startswith('有偏差') else '')
              + (f"，每个分区每小时开关 {a['switches']:.1f} 次" if '阈值' in k else ''))
    for a, b, x, t in (('无偏差，前馈 + PI', '无偏差，阈值开关', 'heat', '加热'), ('有偏差，联合校准', '有偏差，不校正，设定值降至 78.5 %', 'heat', '加热'),
                       ('无偏差，前馈 + PI', '冬季，CO2 固定 800 ppm', 'co2', 'CO2 补给'), ('无偏差，前馈 + PI', '冬季，CO2 固定 800 ppm', 'grow', '干物质增量')):
        g = (V[a][x] / V[b][x] - 1) * 100
        print(f'“{a}”与“{b}”相比，{t} {g.mean():+.1f}%（24 次仿真：{g.min():+.1f}% 至 {g.max():+.1f}%）')


def innov():
    """正式对比：在相同的仿真条件下比较三种校准方法的派车次数与控制效果"""
    rows = sweep([(e, m, th) for e in ENVS for m, ths in METHODS.items() for th in ths], FRESH)
    save('innovation.json', rows)
    show(rows)


def ablate():
    rows = sweep([(e, m, 1.2) for e in ENVS for m in CUT], FRESH)
    save('ablation.json', rows)
    show(rows)


def extra():
    """标称工况下的补充对照，与正式对比采用相同的种子"""
    parts = [list(FRESH)[j:j + PART] for j in range(0, len(FRESH), PART)]
    with Pool(WORKERS, maxtasksperchild=4) as p:
        got = p.map(job_extra, [(name, s) for name in EXTRA for s in parts], chunksize=1)
    n = len(parts)
    rows = {name: {k: sum((g[k] for g in got[j * n:(j + 1) * n]), []) for k in got[0]} for j, name in enumerate(EXTRA)}
    save('extra.json', rows)
    for name, r in rows.items():
        a = {k: np.mean(np.array(r[k], float)) for k in ('visits', 'rings', 'err', 'errM', 'moving', 'over', 'strict')}
        print(f"{name}：日均校准 {a['visits']:.2f} 次（其中突变报警触发 {a['rings']:.2f} 次），湿度偏差估计误差 {a['err']:.3f} %RH"
              f"（漂移过程占 {a['moving']:.0f}% 的时间，其间 {a['errM']:.3f}），高于 85.5 % 的时间占 {a['over']:.2f}%"
              f"（单个分区最高 {max(r['worst']):.0f}%），高于 85 % 的时间占 {a['strict']:.2f}%")


if __name__ == '__main__':
    for k in sys.argv[1:]:
        t = time.time()
        dict(main=main, innov=innov, ablate=ablate, extra=extra)[k]()
        print(f'用时 {time.time() - t:.0f} s', flush=True)
