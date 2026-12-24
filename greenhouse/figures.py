"""绘制结果图。用法：python figures.py 绘制全部；python figures.py drift 绘制单张。

所需仿真在绘图时运行，最多 3 个进程，不保存中间结果。图中数值均由仿真或 results/*.json 计算得到。
代表性仿真与典型日按 middle_run、usual_day 中的固定规则选取，不做人工挑选。
"""
import json
import sys
from multiprocessing import Pool
import numpy as np
import realdata
from car import FIX, JointCar
from experiments import CASES, FRESH, MAIN, OUT, ci
from house import weather
from params import *
from sim import run
from style import *

LINE = dict(color=INK, lw=0.6, ls=(0, (4, 3)))                           # 上下限虚线
RH_SET = 84.0                                                            # 湿度设定值，与 Controller 的默认值一致
ZONE = 2                                                                 # 典型日图采用 3 区：蒸腾、散热与漏风均为设计值
GEAR = dict(heat='加热', fan='风机', window='侧窗', mist='喷雾', shade='遮阳', co2='CO₂ 补给', lamp='补光', drip='滴灌')


def load(name):
    return json.loads((OUT / name).read_text(encoding='utf-8'))


# ---- 代表性仿真与典型日的选取 ----
def middle_run():
    """将 24 次“有偏差，不校正”仿真按湿度超限时间升序排列，取第 12 次，即中间两次中超限较轻的一次"""
    return MAIN[np.argsort(load('main.json')['有偏差，不校正']['over'])[11]]


def usual_day(days, summer=False):
    """日照与气温最接近 24 次仿真平均值的一天，仅依据天气选取，与控制效果无关。返回（种子，从 0 起的日序号）"""
    To, _, G = weather([np.random.default_rng(s) for s in MAIN], days * DAY, summer)
    far = 0
    for v in (To, G):
        v = v.reshape(days, DAY, -1).mean(1)[2:]                         # 与指标统计一致，不计前 2 天
        far = far + ((v - v.mean()) / v.std()) ** 2
    d, k = np.unravel_index(far.argmin(), far.shape)
    return MAIN[k], d + 2


def job(a):
    seed, case = a
    r = run([seed], keep=True, **CASES[case])
    print(f'仿真：{case}，种子 {seed}', flush=True)
    return dict(r['log'], To=r['out']['To'], G=r['out']['G'], first=r['first'], visits=r['visits'])


def simulate(jobs):
    """输入 [(种子, 工况)…]，返回各次仿真的逐分钟记录"""
    with Pool(min(3, len(jobs))) as p:
        return p.map(job, jobs, chunksize=1)


def strip(ax, x, y, color, gap=0.075):
    """单行散点：每点为一次仿真，相近的点上下错开，粗竖线为平均值。须在坐标范围确定后调用"""
    order, up = np.argsort(x, kind='stable'), np.zeros(len(x))
    at = ax.transData.transform(np.c_[x, np.zeros(len(x))])[:, 0] * 72 / ax.figure.dpi                 # 按输出尺寸计算间距，适用于对数轴
    for n, i in enumerate(order):
        near = [up[j] for j in order[:n] if at[i] - at[j] < 2.4]
        up[i] = next(v for k in range(len(x)) for v in (k, -k) if v not in near)
    gap = min(gap, 0.36 / max(1, abs(up).max()))                         # 点数较多时缩小间距，避免超出本行
    ax.scatter(x, y + gap * up, 6, color=color, lw=0, zorder=3)
    ax.plot([np.mean(x)] * 2, [y - 0.36, y + 0.36], color=INK, lw=1.2, zorder=4, solid_capstyle='butt')


def rows(axes, names, hero=None):
    """并排子图共用一列行名，每行使用浅色底纹，重点行为浅紫色"""
    for ax in axes:
        ax.set_ylim(len(names) - 0.5, -0.5)
        ax.spines['left'].set_visible(False)
        ax.tick_params(axis='y', length=0)
        ax.set_yticks(range(len(names)), names if ax is axes[0] else [''] * len(names))
        for i in range(len(names)):
            ax.axhspan(i - 0.43, i + 0.43, color='#F4E9F3' if i == hero else '#F6F4F7', lw=0, zorder=0)
    if hero is not None:
        axes[0].get_yticklabels()[hero].set_weight('bold')


# ---- 图 ----
def system():
    """系统架构：仿真部分、控制器固件与服务端的划分及其接口"""
    fig = canvas(181, 86)
    a = board(fig, 1, 1, 179, 84)
    for x, w, name, text, ls in ((0.4, 42.6, '仿真部分', 'Python', (0, (4, 2.5))), (59, 68, 'ESP32 控制器', 'C + FreeRTOS，运行于 QEMU', '-'), (143, 36, '服务器与客户端', '', '-')):
        a.add_patch(plt.matplotlib.patches.FancyBboxPatch((x, 0.4), w, 73, boxstyle='round,pad=0,rounding_size=2', fc='#F6F4F7', ec=GRAY, lw=0.6, ls=ls, clip_on=False))
        a.text(x + 4 - 0.4 * (x < 1), 6, name, weight='bold', va='center_baseline')
        a.text(x + w - 4, 6, text, ha='right', va='center_baseline', size=6.5)
    box(a, 4, 13, 35, 22, '大棚（4 个分区）', '温度、湿度、CO₂、土壤水分\n加热、风机等 8 种设备\n传感器存在漂移')
    box(a, 4, 48, 35, 20, '巡检小车', '沿通道行驶，逐区停留 3 min\n测量湿度与 CO₂')
    box(a, 62, 13, 18, 22, '总线', '每分钟\n读取传感器\n写入开度')
    box(a, 84, 13, 18, 22, '校准', '估计偏差\n与模型系数\n调度小车', edge=PURPLE, fill='#F4E9F3', bold=True, lw=1.1)
    box(a, 106, 13, 18, 22, '控制', '前馈 + PI\n安全保护')
    box(a, 62, 48, 40, 20, 'Flash', '设定值、偏差估计、模型系数\n离线日志，约 2 d\n双分区固件')
    box(a, 106, 48, 18, 20, '通信', '数据上报\n指令接收\n远程升级')
    box(a, 147, 13, 28, 13, '网页与 APP', 'Vue，three.js')
    box(a, 147, 32, 28, 13, '后端', 'Rust，SQLite')
    box(a, 147, 51.5, 28, 13, 'MQTT 服务器', 'Mosquitto')
    a.text(50.5, 14.5, 'Modbus-', ha='center', va='center_baseline', size=6.5)
    a.text(50.5, 17.8, 'RTU', ha='center', va='center_baseline', size=6.5)
    arrow(a, (39, 24), (62, 24), text='读数', dx=0, dy=-1.8)
    arrow(a, (62, 30.5), (39, 30.5), text='开度', dy=-1.8)
    arrow(a, (80, 24), (84, 24))
    arrow(a, (102, 24), (106, 24))
    arrow(a, (115, 35), (115, 40), (71, 40), (71, 35))
    a.text(93, 42, '执行机构开度', ha='center', va='center_baseline', size=6.5)
    arrow(a, (102, 58), (106, 58), both=True)
    arrow(a, (124, 58), (147, 58), text='状态、事件', dy=-1.9, dx=0.3)
    arrow(a, (147, 62.5), (124, 62.5), text='指令', dy=2.2, dx=-0.3)
    arrow(a, (161, 51.5), (161, 45), both=True)
    arrow(a, (161, 32), (161, 26), both=True)
    a.text(163, 29, '实时推送', va='center_baseline', size=6.5)
    arrow(a, (21.5, 79), (21.5, 68))
    arrow(a, (161, 79), (161, 64.5))
    a.plot([21.5, 161], [79, 79], color=INK, lw=0.8)
    a.text(93, 81.2, '派车任务、测量结果', ha='center', va='center_baseline', size=6.5)
    save(fig, 'system')


def drift():
    """传感器漂移对控制的影响，以及各种校正方法的效果、校准频次与能耗"""
    a, b = simulate([(middle_run(), k) for k in ('有偏差，不校正', '有偏差，联合校准')])
    z = int((a['RH'][2 * DAY:, 0] > RH_LIMIT + 0.5).mean(0).argmax())    # 取超限时间最长的分区
    V, hour = load('main.json'), (np.arange(14 * 24) + 0.5) / 24
    fig = canvas(181, 98)
    ax = panel(fig, 10, 6, 80, 33, 'a', '不校正', 9), panel(fig, 98, 6, 80, 33, 'b', '联合校准')
    for c, L in zip(ax, (a, b)):
        rh, y = (L[k][:, 0, z].reshape(-1, 60).mean(1) for k in ('RH', 'read'))
        c.fill_between(hour, RH_LIMIT, rh, where=rh > RH_LIMIT, interpolate=True, color=WASH, lw=0)
        c.axhline(RH_LIMIT, **LINE)
        c.plot(hour, y, color=GOLD)
        c.plot(hour, rh, color=PURPLE)
        c.set(xlim=(0, 14), ylim=(80, 89), xticks=range(0, 15, 2), yticks=range(80, 90, 2), xlabel='时间/d')
    ax[0].set_ylabel('相对湿度/%')
    ax[1].set_yticklabels([])
    ax[0].text(0.15, RH_LIMIT + 0.15, '上限', va='bottom')
    ax[0].text(7.6, 87.6, '实际湿度', color=PURPLE)
    ax[0].text(7.6, 82.6, '传感器读数', color=GOLD)
    ax[1].text(7.6, 83.9, '实际湿度', color=PURPLE)
    ax[1].text(7.6, 81.2, '传感器读数', color=GOLD)
    went = np.flatnonzero(np.diff((b['x'][:, 0] == ZONE_X[z]).astype(int), prepend=0) == 1) / DAY
    ax[1].plot(went, np.full(len(went), 87.6), ls='', marker='v', ms=3.4, mew=0, color=INK, clip_on=False)
    ax[1].text(went[-1] + 0.3, 87.6, f'现场校准，14 d 内共 {len(went)} 次', va='center_baseline')

    names = {'有偏差，不校正': '不校正', '有偏差，不校正，设定值降至 78.5 %': '不校正，设定值降低 5.5 %RH', '有偏差，仅模型校正': '仅模型校正',
             '有偏差，每 12 h 定时校准': '每 12 h 定时校准', '有偏差，按需校准': '按需校准', '有偏差，联合校准': '联合校准'}
    c, d, e = panel(fig, 41, 56, 63, 34, 'c', '湿度超限', 40), panel(fig, 110, 56, 28, 34, 'd', '校准频次'), panel(fig, 145, 56, 33, 34, 'e', '加热能耗增量')
    c.set_xscale('symlog', linthresh=0.1, linscale=0.5)
    c.set(xlim=(-0.004, 100), xticks=[0, 0.1, 1, 10, 100], xticklabels=['0', '0.1', '1', '10', '100'], xlabel='超过上限的时间占比/%')
    d.set(xlim=(0, 10.5), xticks=range(0, 11, 5), xlabel='频次/(次/d)')
    e.set(xlim=(-8, 36), xticks=range(0, 31, 10), xlabel='相对无偏差工况/%')
    rows((c, d, e), list(names.values()), 5)
    good = np.array(V['无偏差，前馈 + PI']['heat'])
    for i, key in enumerate(names):
        color, r = PURPLE if i == 5 else GRAY, V[key]
        strip(c, np.array(r['over']), i, color)
        strip(e, 100 * (np.array(r['heat']) / good - 1), i, color)       # 相同种子对应相同天气，逐对比较
        n = np.mean(r['visits'])
        d.barh(i, n, 0.42, color=color)
        d.text(n + 0.35, i, f'{n:.1f}' if n else '0', va='center_baseline')
    e.axvline(0, color=INK, lw=0.6, zorder=1)
    c.minorticks_off()
    save(fig, 'drift')


def spy(a):
    """单次仿真中，4 个分区偏差估计标准差的逐分钟记录"""
    seed, fix = a
    got = []

    class Spy(FIX[fix]):
        def step(self, i, *rest):
            super().step(i, *rest)
            got.append(np.sqrt(self.C[0, 0, 0] if fix == 'joint' else self.P[0]))
    run([seed], fix=Spy)
    return np.array(got)


def joint():
    """联合校准：单次现场测量同时校准传感器与温室模型，并由校准后的模型决定派车时机"""
    fig = canvas(181, 106)
    a = board(fig, 1, 6, 88, 44, 'a', '方法原理', 0)
    box(a, 30, 8, 29, 25, '', edge=PURPLE, fill='#F4E9F3', lw=1.1)
    for y, s in ((13, '各分区估计 4 个状态'), (18.4, '湿度测量偏差'), (22.2, '3 个模型系数：'), (26, '蒸腾、通风、'), (29.4, '蒸腾的光照调制')):
        a.text(44.5, y, s, ha='center', va='center_baseline', weight='bold' if y == 13 else 'normal', size=7 if y == 13 else 6.5)
    box(a, 0, 6, 17, 10, '固定传感器', '每分钟采样')
    box(a, 0, 26, 17, 10, '巡检小车', '现场测量')
    box(a, 71, 6, 17, 10, '温室模型', '预测湿度')
    box(a, 71, 26, 17, 10, '控制器', '前馈 + PI')
    arrow(a, (17, 11), (30, 11), text='读数', dy=-1.7)
    arrow(a, (71, 9), (59, 9), text='预测', dy=-1.6)
    arrow(a, (59, 13), (71, 13), text='校准', dy=2.2, color=PURPLE, lw=1.1)
    arrow(a, (59, 31), (71, 31), text='校正值', dy=-1.7)
    arrow(a, (17, 29), (30, 29), text='偏差', dy=-1.7, color=PURPLE, lw=1.1)
    arrow(a, (44.5, 33), (44.5, 41), (8.5, 41), (8.5, 36), color=PURPLE, lw=1.1)
    a.text(26.5, 43, '偏差方差超过阈值时派车', ha='center', va='center_baseline', size=6.5, color=PURPLE)

    seed = middle_run()
    with Pool(2) as p:
        old, new = p.map(spy, [(seed, 'need'), (seed, 'joint')])
    b, z, t = panel(fig, 104, 6, 74, 38, 'b', '偏差估计的不确定度（单个分区）', 12), 1, np.arange(14 * DAY) / DAY
    old, new = np.minimum(old, 1.75), np.minimum(new, 1.75)              # 初始标准差为 2，超出绘图范围
    b.axhline(JointCar(old[0].shape, 0).th[0, 0] ** 0.5, **LINE)
    b.plot(t[::5], old[::5, z], color=GRAY, lw=0.8)
    b.plot(t[::5], new[::5, z], color=PURPLE)
    b.set(xlim=(0, 14), ylim=(0, 1.8), xticks=range(0, 15, 2), yticks=[0, 0.5, 1, 1.5], xlabel='时间/d', ylabel='偏差估计标准差/%RH')
    b.text(13.9, 1.13, '派车阈值', ha='right', va='bottom')
    b.text(2.4, 1.36, '联合校准', color=PURPLE)
    b.text(2.4, 0.1, '按需校准', color='#6B6572')

    D, names = load('innovation.json'), {'标称工况': '标称工况', '模型误差加倍': '模型误差加倍', '误差加倍，蒸腾规律失配': '误差加倍，规律失配', '误差加倍，蒸腾规律反向失配': '误差加倍，规律反向失配'}
    for k, (env, title) in enumerate(names.items()):
        c = panel(fig, 10 + 43.7 * k, 65, 39.5, 31, 'cdef'[k], title, 9 if k == 0 else 1)
        for method, color, label, use in (('need', GRAY, '按需校准', 1.0), ('hurst', GOLD, 'Hurst 等的方法', 11), ('joint', PURPLE, '联合校准', 1.2)):
            R = sorted((r for r in D if r['env'] == env and r['method'] == method), key=lambda r: np.mean(r['visits']))
            x, e = [np.mean(r['visits']) for r in R], np.array([ci(r['err']) for r in R])
            c.fill_between(x, e[:, 1], e[:, 2], color=color, alpha=0.18, lw=0)
            c.plot(x, e[:, 0], color=color, marker='o', ms=3, mfc='white', mew=0.8, label=label)
            j = [r['th'] for r in R].index(use)
            c.plot(x[j], e[j, 0], color=color, marker='o', ms=4)
        c.set_xscale('log')
        c.set(xlim=(0.2, 14), ylim=(0.3, 0.84), xticks=[0.25, 0.5, 1, 2, 4, 8], xticklabels=['0.25', '0.5', '1', '2', '4', '8'], yticks=[0.3, 0.4, 0.5, 0.6, 0.7, 0.8], xlabel='校准频次/(次/d)')
        c.minorticks_off()
        if k:
            c.set_yticklabels([])
        else:
            c.set_ylabel('偏差估计误差/%RH')
            fig.legend(*c.get_legend_handles_labels(), loc='upper left', bbox_to_anchor=(9.5 / 181, 1 - 53.5 / 106), ncols=3, columnspacing=1.6, borderpad=0)
            fig.text(180 / 181, 1 - 55 / 106, '实心点为选定阈值，色带为 95% 置信区间', ha='right', va='center_baseline')
    save(fig, 'joint')


def control():
    """前馈 + PI 与阈值开关、预测控制的对比"""
    seed, day = usual_day(14)
    old, new = simulate([(seed, k) for k in ('无偏差，阈值开关', '无偏差，前馈 + PI')])
    n, fig = 6 * 60, canvas(181, 87)
    t = np.arange(n) / 60
    H = (24, 24, 9, 9)
    for j, (k, name, lim, ticks) in enumerate((('T', '温度/℃', (15.3, 17.8), [15.5, 16, 16.5, 17]), ('RH', '相对湿度/%', (78, 87), [78, 81, 84, 87]), ('heat', '加热/%', (0, 100), [0, 100]), ('fan', '风机/%', (0, 100), [0, 100]))):
        ax = panel(fig, 12, 6 + sum(H[:j]) + 2.5 * j, 66, H[j], 'a' if j == 0 else '', '冬季夜间响应（同一分区）' if j == 0 else '', 11)
        for L, color, label in ((old, GOLD, '阈值开关'), (new, PURPLE, '前馈 + PI')):
            v = L[k][day * DAY:, 0, ZONE][:n]
            ax.plot(t, 100 * v if j > 1 else v, color=color, lw=0.8 if color == GOLD else 1.1, drawstyle='steps-post' if j > 1 else 'default', label=label)
        ax.set(xlim=(0, 6), ylim=lim, xticks=range(7), yticks=ticks)
        ax.set_ylabel(name)
        ax.yaxis.set_label_coords(-0.118, 0.5)
        if j < 3:
            ax.set_xticklabels([])
        if j == 0:
            ax.axhline(T_LIMIT, **LINE)
            ax.text(6.08, T_LIMIT, f'下限 {T_LIMIT:.0f} ℃', va='center_baseline')
            ax.legend(loc='upper right', ncols=2, columnspacing=1.2, bbox_to_anchor=(1, 1.05))
        if j == 1:
            ax.axhline(RH_LIMIT, **LINE)
            ax.text(6.08, RH_LIMIT, f'上限 {RH_LIMIT:.0f}%', va='center_baseline')
    ax.set_xlabel('时刻/h')

    b = panel(fig, 104, 6, 40, 70.5, 'b', '加热能耗与湿度超限（24 次仿真平均）', 10)
    R = [r for r in load('mpc.json')['rows'] if r['env'] == '标称工况' and r['sky'] != '天气不变' and r['method'] != '原 PI']
    switch = run(FRESH[:24], faults=False, smart=False)                  # 与 mpc.py 使用相同的种子
    b.plot(switch['heat'].mean(), switch['over'].mean(), color=GOLD, marker='o', ms=4.5, mew=0)
    b.text(switch['heat'].mean() - 0.004, switch['over'].mean() + 0.03, '阈值开关', color=GOLD, ha='right')
    for method, color, label in (('PI', PURPLE, '前馈 + PI'), ('MPC', INK, '预测控制')):
        r = sorted((r for r in R if r['method'] == method and r['RH_set'] < 85.2), key=lambda r: r['RH_set'])
        b.plot([np.mean(x['heat']) for x in r], [np.mean(x['over']) for x in r], color=color, marker='o', ms=3.5, mfc='white' if method == 'MPC' else color, mew=0.8)
        x = r[-1] if method == 'PI' else r[0]
        b.text(np.mean(x['heat']) + 0.006, np.mean(x['over']) + (0.01 if method == 'PI' else 0.02), label + ('，设定 85%' if method == 'PI' else ''), color=color)
        if method == 'PI':
            for x in r[:-1]:
                b.annotate(f"{x['RH_set']:g}%", (np.mean(x['heat']), np.mean(x['over'])), (3, 3), textcoords='offset points', color=color)
    b.set(xlim=(1.12, 1.34), ylim=(0, 1), xticks=[1.15, 1.2, 1.25, 1.3], yticks=[0, 0.2, 0.4, 0.6, 0.8, 1], xlabel='加热/(kWh/(m²·d))', ylabel='湿度超限时间占比/%')
    c = panel(fig, 158, 6, 22, 70.5, 'c', '加热动作量', 10)
    for x, method, color in ((0, 'PI', PURPLE), (1, 'MPC', INK)):
        v = np.array(next(r for r in R if r['method'] == method and r['RH_set'] == 84)['move_heat'])
        c.scatter(x + np.linspace(-0.16, 0.16, len(v)), v, 6, color=color, lw=0)
        c.plot([x - 0.28, x + 0.28], [v.mean()] * 2, color=INK, lw=1.2)
        c.text(x, v.max() + 0.05, f'{v.mean():.2f}', ha='center')
    c.set(xlim=(-0.6, 1.6), ylim=(0, 1.6), xticks=[0, 1], xticklabels=['前馈\n+ PI', '预测\n控制'], yticks=[0, 0.5, 1, 1.5], ylabel='加热开度每小时累计变化量')
    save(fig, 'control')


def day():
    """冬季与夏季典型日（由 usual_day 选取）。上部为棚内温度、湿度与日照，下部为 8 种设备的开度"""
    winter, summer = usual_day(14), usual_day(8, True)
    L = simulate([(winter[0], '无偏差，前馈 + PI'), (summer[0], '夏季，通风 + 喷雾 + 遮阳')])
    fig, t = canvas(181, 112), np.arange(DAY) / 60
    for j, (log, (_, d), title) in enumerate(zip(L, (winter, summer), ('冬季典型日', '夏季典型日'))):
        x, now, five = 16 + 84 * j, slice(d * DAY, (d + 1) * DAY), lambda v: v.reshape(-1, 5).mean(1).repeat(5)
        top = [panel(fig, x, y, 79, h, n, s, 15 if j == 0 else 1) for y, h, n, s in ((6, 20, 'ab'[j], title), (29, 18, '', ''), (50, 11, '', ''))]
        top[0].axhspan(T_LIMIT, T_HOT, color=LIGHT, lw=0)
        top[0].plot(t, log['To'][now, 0], color=GRAY)
        top[0].plot(t, log['T'][now, 0, ZONE], color=PURPLE)
        top[1].axhspan(60, RH_LIMIT, color=LIGHT, lw=0)
        top[1].plot(t, log['RH'][now, 0, ZONE], color=PURPLE)
        top[2].fill_between(t, five(log['G'][now, 0]), color=GOLD, lw=0)
        for a, lim, ticks, name in zip(top, ((-4, 40), (60, 102), (0, 760)), ([0, 16, 32], [70, 85, 100], [0, 400]), ('温度/℃', '湿度/%', '日照/(W/m²)')):
            a.set(xlim=(0, 24), ylim=lim, xticks=range(0, 25, 6), yticks=ticks, xticklabels=[])
            if j:
                a.set_yticklabels([])
            else:
                a.set_ylabel(name)
                a.yaxis.set_label_coords(-0.115, 0.5)
        for i, (k, name) in enumerate(GEAR.items()):
            a, v = panel(fig, x, 64.5 + 5.1 * i, 79, 3.7), log[k][now, 0, ZONE]
            v = five(v) if k in ('heat', 'fan', 'window', 'co2') else v  # 连续调节的设备取 5 分钟平均以抑制毛刺，开关型设备按原值绘制
            s = np.append(np.flatnonzero(np.diff(v, prepend=-1)), DAY - 1)                 # 仅保留数值变化点，减小文件体积
            a.set_facecolor('#F3F0F5')
            a.fill_between(t[s], v[s], step='post', color=PURPLE, lw=0)
            a.set(xlim=(0, 24), ylim=(0, 1), yticks=[], xticks=range(0, 25, 6))
            a.spines[:].set_visible(False)
            a.tick_params(length=2.5 if i == 7 else 0)
            if i < 7:
                a.set_xticklabels([])
            if j == 0:
                a.text(-0.3, 0.5, name, ha='right', va='center_baseline')
        a.set_xlabel('时刻/h')
        if j == 0:
            top[0].text(0.5, 18.6, '棚内')
            top[0].text(20.8, 10.5, '室外')
            top[0].text(23.7, 27, f'允许 {T_LIMIT:.0f}～{T_HOT:.0f} ℃', ha='right')
            top[1].text(23.7, 62.5, f'允许 {RH_LIMIT:.0f}% 以下', ha='right')
    save(fig, 'day')


def ablation():
    """消融试验：逐项去除联合校准的组成部分"""
    D = [r for r in load('ablation.json') if r['env'] == '标称工况']
    names = ['完整方法', '现场测量不校准模型', '模型不校准', '不含光照调制项', '派车间隔不用模型', '固定信任模型']
    fig = canvas(140, 46)
    b, c, d = panel(fig, 40, 6, 30, 30, 'a', '校准频次', 1), panel(fig, 75, 6, 30, 30, 'b', '偏差估计误差', 1), panel(fig, 110, 6, 28, 30, 'c', '湿度超限', 1)
    rows((b, c, d), names, 0)
    for i, k in enumerate(names):
        r = next(r for r in D if r['method'] == k)
        for ax, key in ((b, 'visits'), (c, 'err'), (d, 'over')):
            m, lo, hi = ci(r[key])
            ax.plot([lo, hi], [i, i], color=PURPLE if i == 0 else GRAY, lw=1.2, solid_capstyle='butt')
            ax.plot(m, i, 'o', ms=3.6, color=PURPLE if i == 0 else GRAY, mew=0, clip_on=False)
            ax.annotate(f'{m:.2f}' if key != 'visits' else f'{m:.1f}', (hi, i), (3, 0), textcoords='offset points', va='center_baseline')
    b.set(xlim=(0, 9), xticks=[0, 4, 8], xlabel='频次/(次/d)')
    c.set(xlim=(0.2, 1.25), xticks=[0.3, 0.6, 0.9, 1.2], xlabel='平均绝对误差/%RH')
    d.set(xlim=(0, 16.5), xticks=[0, 5, 10, 15], xlabel='时间占比/%')
    save(fig, 'ablation')


def reality():
    """日光温室实测数据检验：模型失配较大时，联合校准不能减少派车次数"""
    fig, D = canvas(181, 88), realdata.read()
    for k, (year, name) in enumerate(((2020, '2020 年，暖季，通风口常开'), (2022, '2022 年，冷季，夜间覆盖保温被'))):
        m = realdata.load(year)
        n = len(m['RH']) // DAY
        now = slice((n // 2 - 2) * DAY, (n // 2 + 3) * DAY)              # 取该季节中间的 5 天
        y = realdata.follow(m, realdata.parameters(realdata.OTHER[year]))[now, 0]
        a = panel(fig, 11 + 88 * k, 6, 80, 28, 'ab'[k], name, 10 if k == 0 else 1)
        t = np.arange(5 * DAY) / DAY
        a.plot(t[::5], m['RH'][now][::5], color=INK, label='实测')
        a.plot(t[::5], y[::5], color=GOLD, label='模型预测（参数由另一季节拟合）')
        a.set(xlim=(0, 5), ylim=(0, 122), yticks=[0, 25, 50, 75, 100], xticks=range(6), xlabel='时间/d')
        c = panel(fig, 11 + 88 * k, 51, 80, 28, 'cd'[k], '校准频次与估计误差', 10 if k == 0 else 1)
        for method, color, label in (('need', GRAY, '按需校准'), ('joint', PURPLE, '联合校准')):
            R = sorted((r for r in D['car'] if r['data'] == year and r['method'] == method), key=lambda r: np.mean(r['visits']))
            x, e = [np.mean(r['visits']) for r in R], np.array([ci(r['err']) for r in R])
            c.fill_between(x, e[:, 1], e[:, 2], color=color, alpha=0.18, lw=0)
            c.plot(x, e[:, 0], color=color, marker='o', ms=3, mfc='white', mew=0.8, label=label)
        c.set(xlim=(4, 12) if k == 0 else (10.5, 16.5), ylim=(0.35, 0.8), yticks=[0.4, 0.5, 0.6, 0.7, 0.8], xlabel='校准频次/(次/d)')
        if k:
            a.set_yticklabels([])
            c.set_yticklabels([])
        else:
            a.set_ylabel('相对湿度/%')
            c.set_ylabel('偏差估计误差/%RH')
            a.legend(loc='upper left', ncols=2, columnspacing=1.2)
            c.legend(loc='upper center')
    save(fig, 'reality')


def lane(ax, y, minutes, color):
    """绘制一条时间带，为 minutes 中的分钟着色"""
    m = np.array(sorted(minutes))
    for part in np.split(m, np.flatnonzero(np.diff(m) > 1) + 1):
        ax.barh(y, len(part) / 60, 0.62, left=part[0] / 60, color=color, lw=0)


def faults():
    """故障注入试验：QEMU 中的 ESP32 依次经历任务阻塞、断网与断电（由 faults.py 记录）"""
    F, fig = load('faults.json'), canvas(181, 82)
    R = np.array(F['rows'])
    first, end = int(R[0, 0]), int(R[-1, 0])
    every, t = set(range(first, end)), R[:, 0] / 60
    a, b, c = panel(fig, 27, 13, 150, 22), panel(fig, 27, 38.5, 150, 13), panel(fig, 27, 55, 150, 17)
    a.plot(t, R[:, 1:5], color=PURPLE, lw=0.7)
    a.axhline(RH_LIMIT, **LINE)
    a.set(ylim=(80, 86), yticks=[80, 82, 84, 86], ylabel='各分区\n实际湿度/%')
    a.text(end / 60 - 0.02, RH_LIMIT + 0.12, '上限 85%', ha='right', va='bottom')
    b.plot(t, 100 * R[:, 5], color=GOLD, label='加热')
    b.plot(t, 100 * R[:, 6], color=INK, lw=0.8, label='风机')
    b.set(ylim=(0, 90), yticks=[0, 40, 80], ylabel='平均\n开度/%')
    b.legend(loc='upper right', ncols=2, columnspacing=1.2, bbox_to_anchor=(1, 1.08))
    lane(c, 0, every - set(F['dead']), PURPLE)
    lane(c, 1, every - set(range(F['cut'], F['back'])), PURPLE)
    lane(c, 2, F['live'], PURPLE)
    lane(c, 2, F['late'], GOLD)
    c.set(ylim=(2.6, -0.6), yticks=range(3), yticklabels=['控制器运行', '网络连接', '服务器数据'], xlabel='时刻')
    c.tick_params(axis='y', length=0)
    c.spines['left'].set_visible(False)
    c.text((F['cut'] + F['off']) / 120, 2, '恢复后补传', ha='center', va='center_baseline', color='white', size=6.5)
    stuck = [s for s in sorted(F['dead']) if s % 90 == 0]
    marks = [(stuck[0], '任务阻塞\n看门狗 10 s 后复位'), (F['cut'], '网络中断\n本地控制持续'), (F['off'], f"断电 {F['dark']} min\n上电后恢复控制"), (stuck[1], '再次阻塞'),
             (F['back'], f"网络恢复，{F['fill']:.0f} s 内补传\n{len(F['late'])} min 的数据")]
    for x, text in marks:
        for ax in (a, b, c):
            ax.axvline(x / 60, color=GRAY, lw=0.6, ls=(0, (1, 1.5)), zorder=0)
        a.annotate(text, (x / 60, 86), (0, 4), textcoords='offset points', ha='center', va='bottom', size=6.5, linespacing=1.25)
    ticks = np.arange(np.ceil(first / 30), end / 30 + 0.01) / 2
    for ax in (a, b, c):
        ax.set(xlim=(first / 60, end / 60), xticks=ticks)
        ax.set_xticklabels([f'{int(x)}:{int(x % 1 * 60):02d}' for x in ticks] if ax is c else [])
        ax.yaxis.set_label_coords(-0.05, 0.5)
    save(fig, 'faults')


FIGURES = dict(system=system, drift=drift, joint=joint, control=control, day=day, ablation=ablation, reality=reality, faults=faults)

if __name__ == '__main__':
    for name in sys.argv[1:] or FIGURES:
        FIGURES[name]()
        print(f'已绘制 {name}', flush=True)
