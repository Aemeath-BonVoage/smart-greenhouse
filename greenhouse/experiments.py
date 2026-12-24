"""对比试验，结果存到 results/*.json，并打印成表。

    python experiments.py main    各种情况下的加热、超限、长势，约 2 分钟
    python experiments.py innov   三种核对办法的正式对比，约 25 分钟
    python experiments.py ablate  创新点逐项去掉，看每一项有没有用，约 10 分钟

三批仿真分开用，种子互不重复：
    MAIN   各种情况的对比
    TUNE   选参数
    FRESH  核对办法的正式对比，选参数时没有用过
"""
import json
import re
import sys
import time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from car import FIX, JointCar
from controller import tune_pi
from hurst import HurstCar
from sim import run

OUT = Path(__file__).parent / 'results'
MAIN, TUNE, FRESH = range(100, 124), range(300, 324), range(1000, 1096)
WORKERS, PART = 5, 48                                                    # 最多几个进程，每个进程一次算多少个仿真

OK, HOT = dict(faults=False), dict(faults=False, summer=True, days=8)          # 传感器正常；夏天
CASES = {
    '传感器正常，阈值开关': dict(OK, smart=False),
    '传感器正常，前馈 + PI': OK,
    '传感器正常，前馈不算温度变化': dict(OK, ramp=False),
    '会读偏，不处理': {},
    '会读偏，只靠模型修正': dict(fix='model'),
    '会读偏，小车每 12 小时巡检一圈': dict(fix='round'),
    '会读偏，小车按需核对': dict(fix='need'),
    '会读偏，创新点': dict(fix='joint'),
    '会读偏，不处理，设定值压到 78.5%': dict(target=(16.1, 78.5)),
    '冬天，去掉前馈': dict(OK, known=False),
    '冬天，CO2 固定 800 ppm': dict(OK, co2=800.0),
    '冬天，不补光': dict(OK, off=('lamp',)),
    '冬天，不补光也不补 CO2': dict(OK, off=('lamp', 'co2')),
    '夏天，只开风机和侧窗': dict(HOT, off=('mist', 'shade')),
    '夏天，加喷雾': dict(HOT, off=('shade',)),
    '夏天，加喷雾和遮阳': HOT,
}

# 真大棚和控制器用的模型差多少。后三种用来做压力测试
ENVS = {'原来的设定': {}, '模型误差加倍': dict(wide=2.0), '误差加倍，蒸腾规律也不对': dict(wide=2.0, day_err=0.2),
        '误差加倍，规律反着错': dict(wide=2.0, day_err=-0.2)}
# 核对办法和要试的派车阈值。hurst 的阈值是“平均每个区隔多少小时去一次”，另外两种是方差
METHODS = {'need': [1.0, 2.0, 3.0, 4.0], 'hurst': [11, 24, 50, 75], 'joint': [0.9, 1.2, 1.6, 2.5]}


# ---- 创新点逐项去掉 ----
class NoTeach(JointCar):
    """小车测完只修正传感器，不拿去校准模型"""
    def learn(self, k, z, m, model):
        C = self.C[:, :, k, z]
        both, left = C[0, 1:].copy(), self.R / (C[0, 0] + self.R)
        C[0, 1:] = C[1:, 0] = 0                                          # 当成读偏和系数没有关系，修正就传不过去
        super().learn(k, z, m, model)
        C[0, 1:] = C[1:, 0] = both * left


class NoModelFix(JointCar):
    """模型的系数不校准，只用它盯着读数"""
    QA, SD = 0.0, 0.0


class NoLight(JointCar):
    """模型里不算蒸腾随光变"""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.C[3, 3] = 0

    def wait(self, alarm):
        super().wait(alarm)
        self.C[3, 3] = 0


class NoWatch(JointCar):
    """两次出车之间不看模型，只靠小车"""
    def watch(self, i, model):
        pass


class AlwaysTrust(JointCar):
    """不管模型准不准，一直按同样的把握用它"""
    def watch(self, i, model):
        self.var[:] = 0
        super().watch(i, model)


CUT = {'完整': JointCar, '小车的测量不用来校准模型': NoTeach, '模型不校准': NoModelFix, '模型不算随光变': NoLight, '出车之间不看模型': NoWatch, '一直相信模型': AlwaysTrust}


# ---- 批量跑 ----
def save(name, data):
    """一组数写在一行里，改了哪一组，看 git 的记录一眼就知道"""
    OUT.mkdir(exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    (OUT / name).write_text(re.sub(r'\[[^][{}"]*]', lambda m: ' '.join(m[0].split()), text), encoding='utf-8', newline='\n')


def plain(r, digits=5):
    """变成能存 JSON 的样子。算不出来的（比如没有改正）存成 null"""
    return {k: [None if np.isnan(x) else float(f'{x:.{digits}g}') for x in np.asarray(v, float)] for k, v in r.items()}


def job_main(name):
    return name, plain(run(MAIN, **CASES[name]))


KEYS = 'visits first dist over worst err off errC heat delay'.split()          # 含义见 sim.run 的结尾


def job_sweep(a):
    """一种条件、一种办法、一个阈值，一批种子"""
    env, method, th, seeds = a
    fix = HurstCar if method == 'hurst' else CUT.get(method) or FIX[method]
    r = run(seeds, fix=fix, car_kw=dict(th=th), **ENVS[env])
    return plain({k: r[k] for k in KEYS})


def sweep(rows, seeds):
    """rows：[(条件, 办法, 阈值)…]。返回同样顺序的结果，每行是全部种子的指标"""
    parts = [list(seeds)[j:j + PART] for j in range(0, len(seeds), PART)]
    with Pool(WORKERS, maxtasksperchild=4) as p:
        got = p.map(job_sweep, [(*r, s) for r in rows for s in parts], chunksize=1)
    n = len(parts)
    return [dict(env=e, method=m, th=th, **{k: sum((g[k] for g in got[j * n:(j + 1) * n]), []) for k in KEYS}) for j, (e, m, th) in enumerate(rows)]


def ci(d):
    """平均值和 95% 区间，按仿真重抽样"""
    d = np.asarray(d, float)
    i = np.random.default_rng(0).integers(0, len(d), (4000, len(d)))
    return d.mean(), *np.percentile(d[i].mean(1), (2.5, 97.5))


def show(rows):
    """每行和同一条件下的第一行逐个仿真相减"""
    first = {}
    for r in rows:
        if r['env'] not in first:
            first[r['env']] = r
            print('==', r['env'])
        a, base = {k: np.array(r[k], float) for k in KEYS}, first[r['env']]
        d = a['delay']
        text = '' if r is base else '；比第一行：' + '，'.join('{} {:+.3f}（{:+.3f}～{:+.3f}）'.format(name, *ci(a[k] - np.array(base[k], float)))
                                                      for k, name in (('err', '误差'), ('over', '超限'), ('heat', '加热')))
        print(f"  {r['method']} 阈值 {r['th']:g}：每天测 {a['visits'].mean():.2f} 次（头两天一共 {a['first'].mean():.1f} 次）、走 {a['dist'].mean():.0f} m，湿度误差 {a['err'].mean():.3f}（带正负号 {a['off'].mean():+.2f}），"
              f"超限 {a['over'].mean():.2f}%（最差一区平均 {a['worst'].mean():.2f}%，最坏一次 {a['worst'].max():.0f}%），CO2 误差 {a['errC'].mean():.0f} ppm，"
              f"加热 {a['heat'].mean():.4f}，突然读偏 {np.nanmedian(d):.0f} 分钟改正（没改正 {np.isnan(d).sum()} 次）{text}")


def main():
    print('PI 整定（增益，时间常数，Kp，Ti）：', {k: np.round(v, 4).tolist() for k, v in tune_pi().items()})
    with Pool(WORKERS) as p:
        V = dict(p.imap(job_main, CASES))
    save('main.json', V)
    V = {c: {k: np.array(v, float) for k, v in r.items()} for c, r in V.items()}
    for k, r in V.items():
        a = {x: np.nanmean(y) for x, y in r.items() if not np.isnan(y).all()}
        if k[0] == '夏':
            print(f"{k}：最高 {a['peak']:.1f} ℃（室外 {a['outside']:.1f}），每天超过 32 ℃ {a['hot']:.1f} 小时，长 {a['grow']:.1f} g")
            continue
        late = np.isnan(r['delay']).sum() > 12
        fixed = '多数没改正' if late else f"突然读偏后 {np.median(np.nan_to_num(r['delay'], nan=1e9)):.0f} 分钟改正"
        print(f"{k}：加热 {a['heat']:.3f}，超限 {a['over']:.2f}%（最差一区 {a['worst']:.2f}%），偏冷 {a['cold']:.1f}%，补 CO2 {a['co2']:.0f} g，"
              f"白天 {a['ppm']:.0f} ppm，长 {a['grow']:.1f} g，光照不够 {a['dark']:.0f}% 的天数，浇水 {a['water']:.2f} mm，土壤 {a['dry']:.0f}～{a['wet']:.0f}%"
              + (f"；湿度误差 {a['err']:.2f}，CO2 误差 {a['errC']:.0f} ppm，头两天测 {a['first']:.1f} 次，以后每天 {a['visits']:.1f} 次，{fixed}" if k[0] == '会' else '')
              + (f"，每区每小时开关 {a['switches']:.1f} 次" if '阈值' in k else ''))
    for a, b, x, t in (('传感器正常，前馈 + PI', '传感器正常，阈值开关', 'heat', '加热'), ('会读偏，创新点', '会读偏，不处理，设定值压到 78.5%', 'heat', '加热'),
                       ('传感器正常，前馈 + PI', '冬天，CO2 固定 800 ppm', 'co2', '补 CO2'), ('传感器正常，前馈 + PI', '冬天，CO2 固定 800 ppm', 'grow', '长势')):
        g = (V[a][x] / V[b][x] - 1) * 100
        print(f'“{a}”和“{b}”比，{t} {g.mean():+.1f}%（24 次里 {g.min():+.1f}% 到 {g.max():+.1f}%）')


def innov():
    """正式对比：同样的仿真，三种核对办法，看出车次数和控制效果"""
    rows = sweep([(e, m, th) for e in ENVS for m, ths in METHODS.items() for th in ths], FRESH)
    save('innovation.json', rows)
    show(rows)


def ablate():
    rows = sweep([(e, m, 1.2) for e in ENVS for m in CUT], FRESH)
    save('ablation.json', rows)
    show(rows)


if __name__ == '__main__':
    for k in sys.argv[1:]:
        t = time.time()
        dict(main=main, innov=innov, ablate=ablate)[k]()
        print(f'用时 {time.time() - t:.0f} s', flush=True)
