"""对比试验。用法：python experiments.py main|innov|all，结果存到 results/*.json，并打印成表。

三批仿真分开用，种子互不重复：
    MAIN   方案里原有的对比（14 种情况）
    TUNE   给创新点和对照方法选参数
    FRESH  创新点的正式对比，选参数时没有用过
"""
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path
import numpy as np
from controller import tune_pi
from sim import run

OUT = Path(__file__).parent / 'results'
MAIN, TUNE, FRESH = range(100, 124), range(300, 324), range(500, 524)
WORKERS = 6

OK, HOT = dict(faults=False), dict(faults=False, summer=True, days=8)          # 传感器正常；夏天
CASES = {
    '传感器正常，阈值开关': dict(OK, smart=False),
    '传感器正常，前馈 + PI': OK,
    '会读偏，不处理': {},
    '会读偏，只靠模型修正': dict(fix='model'),
    '会读偏，小车每 12 小时巡检一圈': dict(fix='round'),
    '会读偏，小车按需核对': dict(fix='need'),
    '会读偏，不处理，设定值压到 78.5%': dict(target=(16.1, 78.5)),
    '冬天，去掉前馈': dict(OK, known=False),
    '冬天，CO2 固定 800 ppm': dict(OK, co2=800.0),
    '冬天，不补光': dict(OK, off=('lamp',)),
    '冬天，不补光也不补 CO2': dict(OK, off=('lamp', 'co2')),
    '夏天，只开风机和侧窗': dict(HOT, off=('mist', 'shade')),
    '夏天，加喷雾': dict(HOT, off=('shade',)),
    '夏天，加喷雾和遮阳': HOT,
}

# 真大棚和控制器用的模型差多少。后两种只用来做压力测试
ENVS = {'原来的设定': {}, '模型误差加倍': dict(wide=2.0), '误差加倍，蒸腾规律也不对': dict(wide=2.0, day_err=0.2)}
METHODS = {'need': [1.0, 2.0, 3.0, 4.0], 'joint': [0.5, 0.8, 1.2, 2.4]}         # 核对办法和要试的派车阈值


def save(name, data):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def plain(r):
    return {k: np.asarray(v, float).tolist() for k, v in r.items()}


def job_main(name):
    return name, plain(run(MAIN, **CASES[name]))


def job_sweep(a):
    """一种核对办法、一种条件，几个派车阈值一起跑。返回几行，每行一个阈值"""
    env, method, seeds, ths = a
    n = len(seeds)
    r = run(list(seeds) * len(ths), fix=method, car_kw=dict(th=np.repeat(ths, n)), **ENVS[env])
    cut = lambda k, j: np.asarray(r[k][j * n:(j + 1) * n], float).tolist()
    return [dict(env=env, method=method, th=th, **{k: cut(k, j) for k in ('visits', 'dist', 'over', 'worst', 'err', 'errC', 'heat', 'delay')})
            for j, th in enumerate(ths)]


def sweep(methods, seeds, envs=ENVS):
    """methods：{办法: [阈值…]}。返回所有行"""
    jobs = [(e, m, seeds, ths) for e in envs for m, ths in methods.items()]
    with Pool(min(WORKERS, len(jobs))) as p:
        return [row for rows in p.imap(job_sweep, jobs) for row in rows]


def main():
    print('PI 整定（增益，时间常数，Kp，Ti）：', {k: np.round(v, 4).tolist() for k, v in tune_pi().items()})
    with Pool(WORKERS) as p:
        V = dict(p.imap(job_main, CASES))
    save('main.json', V)
    for k, r in V.items():
        a = {x: np.nanmean(y) for x, y in r.items() if not np.all(np.isnan(y))}
        if k[0] == '夏':
            print(f"{k}：最高 {a['peak']:.1f} ℃（室外 {a['outside']:.1f}），每天超过 32 ℃ {a['hot']:.1f} 小时，长 {a['grow']:.1f} g")
            continue
        late = np.isnan(r['delay']).sum() > 12
        fixed = '多数没改正' if late else f"突然读偏后 {np.median(np.nan_to_num(r['delay'], nan=1e9)):.0f} 分钟改正"
        print(f"{k}：加热 {a['heat']:.3f}，超限 {a['over']:.1f}%（最差一区 {a['worst']:.1f}%），偏冷 {a['cold']:.1f}%，补 CO2 {a['co2']:.0f} g，"
              f"白天 {a['ppm']:.0f} ppm，长 {a['grow']:.1f} g，光照不够 {a['dark']:.0f}% 的天数，浇水 {a['water']:.2f} mm，土壤 {a['dry']:.0f}～{a['wet']:.0f}%"
              + (f"；湿度误差 {a['err']:.2f}，CO2 误差 {a['errC']:.0f} ppm，每天测 {a['visits']:.1f} 次，{fixed}" if k[0] == '会' else '')
              + (f"，每区每小时开关 {a['switches']:.1f} 次" if '阈值' in k else ''))
    for a, b, x, t in (('传感器正常，前馈 + PI', '传感器正常，阈值开关', 'heat', '加热'), ('会读偏，小车按需核对', '会读偏，不处理，设定值压到 78.5%', 'heat', '加热'),
                       ('传感器正常，前馈 + PI', '冬天，CO2 固定 800 ppm', 'co2', '补 CO2'), ('传感器正常，前馈 + PI', '冬天，CO2 固定 800 ppm', 'grow', '长势')):
        g = (np.array(V[a][x]) / np.array(V[b][x]) - 1) * 100
        print(f'“{a}”和“{b}”比，{t} {g.mean():+.1f}%（24 次里 {g.min():+.1f}% 到 {g.max():+.1f}%）')


def innov():
    """创新点的正式对比：同样的仿真，不同核对办法，看出车次数和控制效果"""
    rows = sweep(METHODS, FRESH)
    save('innovation.json', rows)
    show(rows)


def show(rows):
    env = None
    for r in rows:
        if r['env'] != env:
            env = r['env']
            print('==', env)
        a = {k: np.mean(r[k]) for k in ('visits', 'dist', 'over', 'worst', 'err', 'errC', 'heat')}
        d = np.array(r['delay'], float)
        print(f"  {r['method']:6s} 阈值 {r['th']:.2f}：每天测 {a['visits']:.1f} 次、走 {a['dist']:.0f} m，超限 {a['over']:.2f}%（最差一区 {a['worst']:.2f}%），"
              f"湿度误差 {a['err']:.2f}，CO2 误差 {a['errC']:.0f} ppm，加热 {a['heat']:.3f}，改正 {np.nanmedian(d):.0f} 分钟（没改正 {np.isnan(d).sum()} 次）")


if __name__ == '__main__':
    what, t = (sys.argv[1:] or ['all'])[0], time.time()
    for k, f in dict(main=main, innov=innov).items():
        if what in (k, 'all'):
            f()
    print(f'用时 {time.time() - t:.0f} s')
