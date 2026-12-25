"""绘制结果图。用法：python figures.py 绘制全部；python figures.py drift 绘制单张。

所需仿真在绘图时运行，最多 3 个进程，不保存中间结果。图中数值均由仿真或 results/*.json 计算得到。
代表性仿真与典型日按 middle_run、usual_day 中的固定规则选取，不做人工挑选。
"""
import json
import sys
from multiprocessing import Pool
import numpy as np
import realdata
from car import FIX
from experiments import CASES, FRESH, MAIN, OUT, ci
from house import weather
from params import *
from sim import run
from style import *

LINE = dict(color=INK, lw=0.6, ls=(0, (4, 3)))                           # 上下限虚线
ZONE = 2                                                                 # 典型日图采用 3 区：蒸腾、散热与漏风均为设计值
EVENT = (0, (3.6, 1.8))                                                  # 示意图中由事件触发的信号
WAYS = {                                                                 # 各校准方法的线型与标记，灰度打印时仍可区分
    'need': dict(label='按需校准', color=GRAY, marker='s', ls=(0, (3, 1.5))),
    'hurst': dict(label='Hurst 等的方法', color=GOLD, marker='^', ls=(0, (6, 1.5, 1, 1.5))),
    'joint': dict(label='联合校准', color=PURPLE, marker='o'),
}
USE = dict(need=1.0, hurst=11, joint=1.2)                                # 选定的派车阈值，含义见 experiments.METHODS
GEAR = dict(heat='加热', fan='风机', window='侧窗', mist='喷雾', shade='遮阳', co2='CO₂ 补给', lamp='补光', drip='滴灌')


def load(name):
    return json.loads((OUT / name).read_text(encoding='utf-8'))


# ---- 代表性仿真与典型日的选取 ----
def middle_run():
    """将 24 次“有偏差，不校正”仿真按湿度超限时间升序排列，取第 12 次，即中间两次中超限较轻的一次"""
    return MAIN[np.argsort(load('main.json')['有偏差，不校正']['over'])[11]]


def usual_day(days, summer=False):
    """太阳辐射与气温最接近 24 次仿真平均值的一天，仅依据天气选取，与控制效果无关。返回（种子，从 0 起的日序号）"""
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
            ax.axhspan(i - 0.43, i + 0.43, color=TINT if i == hero else PALE, lw=0, zorder=0)
    if hero is not None:
        axes[0].get_yticklabels()[hero].set_weight('bold')


def tradeoff(ax, rows, method):
    """校准频次与偏差估计误差：每点对应一个派车阈值，误差线为 95 % 置信区间，实心点为选定的阈值"""
    R, way = sorted((r for r in rows if r['method'] == method), key=lambda r: np.mean(r['visits'])), WAYS[method]
    x, (m, lo, hi) = [np.mean(r['visits']) for r in R], np.transpose([ci(r['err']) for r in R])
    ax.errorbar(x, m, (m - lo, hi - m), ms=3.2, mfc='white', mew=0.8, elinewidth=0.8, **way)
    j = [r['th'] for r in R].index(USE[method])
    ax.plot(x[j], m[j], ms=3.2, mew=0.8, color=way['color'], marker=way['marker'], zorder=5)


def keys(ax, *names, **kw):
    """方法图例"""
    ax.legend([plt.Line2D([], [], ms=3.2, mfc='white', mew=0.8, **WAYS[n]) for n in names], [WAYS[n]['label'] for n in names], handlelength=2.6, **kw)


# ---- 图 ----
def system():
    """系统架构：各程序的组成、接口与数据流"""
    fig = canvas(181, 92)
    a = board(fig, 1, 1, 179, 90)
    block(a, 0.4, 0.4, 178.2, 8.6, 'MQTT 服务器（Mosquitto）')
    group(a, 46, 24.4, 97, 65.2, 'ESP32 控制器', 'C，FreeRTOS', at=30.6)
    group(a, 155, 45, 23.6, 44.6, '现场设备（仿真）', at=1.6)
    block(a, 0.4, 32, 28, 17, '后端', 'Rust，SQLite', '存储、报警、权限')
    block(a, 0.4, 74, 28, 12, '网页端与 APP', 'Vue 3，three.js')
    block(a, 49, 32, 16, 54, '通信任务', 'MQTT 收发', '远程升级')
    block(a, 76.6, 32, 39, 13, '校准任务', '估计传感器偏差，调度小车', new=True)
    block(a, 76.6, 73, 39, 13, '控制任务', '计算设备开度，安全保护')
    block(a, 123, 32, 17, 54, '总线任务', 'Modbus-RTU', '主站')
    store(a, 76.6, 53.5, 11, 11, '离线日志')
    store(a, 104.6, 53.5, 11, 11, '校准结果', '设定计划')
    block(a, 155, 24.4, 23.6, 13, '巡检小车（仿真）', '测量湿度、CO₂', new=True)
    block(a, 157, 51, 19.6, 13, '传感器', '温度、湿度、', 'CO₂、土壤水分')
    block(a, 157, 66.5, 19.6, 9, '执行机构', '加热等 8 种')
    block(a, 157, 78, 19.6, 8, '室外气象站')
    # 与 MQTT 服务器之间
    wire(a, (6, 32), (6, 9))
    wire(a, (17, 9), (17, 32))
    wire(a, (53.5, 32), (53.5, 9))
    wire(a, (60.5, 9), (60.5, 32))
    wire(a, (162.4, 9), (162.4, 24.4), new=True)
    wire(a, (166, 24.4), (166, 9), new=True)
    # 后端与客户端、固件下载
    wire(a, (3, 74), (3, 49), ends='<>')
    wire(a, (15.6, 49), (15.6, 74))
    wire(a, (28.4, 40.5), (49, 40.5))
    # 控制器内部
    wire(a, (76.6, 35.8), (65, 35.8), new=True)
    wire(a, (65, 41.8), (76.6, 41.8), new=True)
    wire(a, (76.6, 59), (65, 59))
    wire(a, (65, 77), (76.6, 77))
    wire(a, (76.6, 82.4), (65, 82.4))
    wire(a, (82.1, 45), (82.1, 53.5))
    wire(a, (82.1, 73), (82.1, 64.5))
    wire(a, (110.1, 45), (110.1, 53.5), ends='<>')
    wire(a, (110.1, 73), (110.1, 64.5), ends='<>')
    wire(a, (94.4, 73), (94.4, 45), new=True)
    wire(a, (97.8, 45), (97.8, 73), new=True)
    wire(a, (123, 40.5), (115.6, 40.5), new=True)
    wire(a, (123, 77), (115.6, 77))
    wire(a, (115.6, 82.4), (123, 82.4))
    # 总线
    wire(a, (157, 57.5), (140, 57.5))
    wire(a, (140, 71), (157, 71))
    wire(a, (157, 82), (140, 82))
    label(a, (5, 20.5, '指令', 'right'), (18.2, 18.8, '状态、事件、', 'left'), (18.2, 22.2, '响应、小车位置', 'left'), (52.2, 15.4, '状态、事件、', 'right'), (52.2, 18.8, '响应、派车指令', 'right'),
          (61.8, 15.4, '指令、', 'left'), (61.8, 18.8, '测量结果', 'left'), (161.2, 17, '派车指令', 'right'), (167.2, 15.4, '测量结果、', 'left'), (167.2, 18.8, '位置', 'left'),
          (4.2, 58.3, 'HTTP', 'left'), (4.2, 61.7, '指令、', 'left'), (4.2, 65.1, '查询', 'left'),
          (16.8, 56.6, 'WebSocket', 'left'), (16.8, 60, '实时数据、', 'left'), (16.8, 63.4, '报警、', 'left'), (16.8, 66.8, '指令结果', 'left'),
          (37.2, 38.1, 'HTTP：固件'), (70.8, 33.6, '派车指令'), (70.8, 39.6, '测量结果'), (70.8, 53.2, '状态、'), (70.8, 56.6, '事件'),
          (83.2, 49.2, '事件', 'left'), (83.2, 67.2, '状态、', 'left'), (83.2, 70.6, '事件', 'left'), (71, 74.8, '指令'), (71, 80.2, '响应'),
          (93.4, 57.4, '校准', 'right'), (93.4, 60.8, '请求', 'right'), (98.8, 57.4, '偏差', 'left'), (98.8, 60.8, '估计', 'left'),
          (119.6, 34.9, '读数、'), (119.4, 38.3, '开度'), (119.6, 71.4, '读数、'), (119.4, 74.8, '开度'), (119.2, 80.2, '开度'),
          (149, 55.3, '读数'), (149, 68.8, '开度'), (149, 79.8, '室外气象'))
    save(fig, 'system')


def loop():
    """控制系统框图：以单个分区的湿度回路为例"""
    fig = canvas(181, 114)
    a = board(fig, 1, 1, 179, 112)
    group(a, 16, 0.4, 86, 111, 'ESP32 控制器', '控制周期 1 min')
    a.add_patch(Rectangle((107.5, 0.4), 67.5, 111, fc='none', ec=GRAY, lw=0.6, zorder=0))
    words(a, 109.5, 4, '现场', 'left', 7, weight='bold')
    F, M, B, C, E, J = 17.5, 38, 59, 86, 103, JOIN                        # 各行中心线：前馈、前向通道、反馈通道、现场测量、派车
    # 前向通道
    wire(a, (0, M), (27 - J, M))
    wire(a, (27 + J, M), (39.5, M))
    block(a, 39.5, M - 6, 15, 12, 'PI 控制器', '正作用')
    wire(a, (54.5, M), (61 - J, M))
    wire(a, (61 + J, M), (69, M))
    block(a, 69, M - 6, 27, 12, '限幅与优先级选择', '安全保护 > 手动 > 自动')
    wire(a, (80, 25), (80, M - 6))
    wire(a, (96, M), (119, M))
    block(a, 119, M - 6, 12, 12, '风机')
    wire(a, (131, M), (138, M))
    block(a, 138, M - 7, 23, 14, '温室分区', '水汽、热量平衡')
    wire(a, (161, M), (179, M))
    junction(a, 27, M)
    junction(a, 61, M)
    # 前馈与扰动
    dot(a, 21, M)
    wire(a, (21, M), (21, F), (48, F))
    block(a, 48, F - 6, 26, 12, '前馈计算', '由模型求所需开度')
    wire(a, (61, F + 6), (61, M - J))
    wire(a, (61, 5.5), (61, F - 6))
    block(a, 119, F - 6, 12, 12, '气象站')
    wire(a, (160, F), (131, F))
    wire(a, (119, F), (74, F))
    dot(a, 144, F)
    wire(a, (144, F), (144, M - 7))
    wire(a, (155, 23), (155, M - 7))
    # 反馈通道
    dot(a, 168, M)
    wire(a, (168, M), (168, B), (161, B))
    block(a, 138, B - 6, 23, 12, '固定湿度传感器')
    wire(a, (138, B), (125 + J, B))
    wire(a, (125, 50.5), (125, B - J))
    junction(a, 125, B)
    wire(a, (125 - J, B), (61 + J, B))
    junction(a, 61, B)
    wire(a, (61 - J, B), (27, B), (27, M + J))
    # 联合校准
    block(a, 44, 71, 34, 20, '联合校准估计器', '扩展卡尔曼滤波', '估计偏差 $b$ 与模型系数 $\\theta$', new=True)
    wire(a, (61, 71), (61, B + J), new=True)
    dot(a, 95.5, B)
    wire(a, (95.5, B), (95.5, 76), (78, 76), new=True)
    wire(a, (34, 81), (44, 81), new=True)
    dot(a, 168, B)
    wire(a, (168, B), (168, C), (161, C), new=True)
    block(a, 138, C - 6, 23, 12, '巡检小车', '停留测量 3 min', new=True)
    wire(a, (144, 72), (144, C - 6), new=True)
    wire(a, (138, C), (78, C), new=True)
    block(a, 46, E - 5.5, 30, 11, '派车判据', '$P_b$ > 1.2 (%RH)²', new=True)
    wire(a, (61, 91), (61, E - 5.5), new=True)
    wire(a, (76, E), (149.5, E), (149.5, C + 6), new=True, ls=EVENT)
    label(a, (34.1, M - 2.4, '控制误差'), (0, M - 2.4, '设定值 $y^{\\!*}$', 'left'), (168, M - 2.4, '实际湿度 $y$'), (113.2, M - 2.4, '开度 $u$'), (161, F, '室外气象 $d$', 'left'),
          (156.4, 23.2, '开门、洒水等', 'left'), (156.4, 26.6, '不可测扰动', 'left'), (125, 48.4, '偏差 $b$、噪声'), (145.4, 74, '测量误差', 'left'),
          (79.5, B - 2.4, '读数 $y_\\mathrm{m}$'), (43, B - 2.4, '校正值 $y_\\mathrm{c}$'), (62.4, 66.4, '偏差估计 $\\hat{b}$', 'left'), (62.4, 94.2, '方差 $P_b$', 'left'),
          (122.8, C - 2.4, '小车测量值 $y_\\mathrm{r}$'), (122.8, E - 2.4, '派车指令'),
          (33, 77.4, '开度 $u$', 'right'), (33, 81, '温度 $T$', 'right'), (33, 84.6, '室外气象 $d$', 'right'), (62.4, 7.4, '温度 $T$', 'left'),
          (81.4, 27, '手动开度、温度 $T$', 'left'))
    for x, y, s in ((22.9, M - 1.9, '+'), (25, M + 4.4, '−'), (56.9, M - 1.9, '+'), (59, M - 4.4, '+'),
                    (129.1, B - 1.9, '+'), (123, B - 4.4, '+'), (65.1, B - 1.9, '+'), (59, B + 4.4, '−')):
        a.text(x, y, s, ha='center', va='center')
    save(fig, 'loop')


def estimator():
    """联合校准估计器的结构，即 loop 中同名方框的内部。紫色信号与 loop 相同，黑色为估计器的内部信号"""
    fig = canvas(181, 71)
    a = board(fig, 1, 1, 179, 69)
    R, Y, L, J = 24, 37.5, 53, JOIN                                        # 各行中心线：模型残差、读数、现场测量
    group(a, 40, 0.4, 104, 61.6, '联合校准估计器', new=True)
    block(a, 46, 13, 28, 16, '水汽平衡模型', '系数 $\\hat{\\theta}$')
    wire(a, (31, 21), (46, 21), new=True)
    wire(a, (74, 16.5), (117, 16.5))
    wire(a, (74, R), (94 - J, R))
    junction(a, 94, R)
    wire(a, (94 + J, R), (117, R))
    wire(a, (31, Y), (94, Y), ends='', new=True)
    wire(a, (94, Y), (94, R + J))
    wire(a, (94, Y), (94, 41))
    dot(a, 94, Y)
    block(a, 84.5, 41, 19, 5.6, '同时段平均')
    wire(a, (94, 46.6), (94, L - J))
    junction(a, 94, L)
    block(a, 15, L - 7, 21, 14, '巡检小车', '停留测量 3 min', new=True)
    wire(a, (0, L), (15, L), new=True)
    wire(a, (36, L), (94 - J, L), new=True)
    wire(a, (94 + J, L), (117, L))
    block(a, 117, 13, 24, 46, '扩展卡尔曼滤波', '状态：偏差 $b$、', '模型系数 $\\theta$')
    wire(a, (129, 13), (129, 9), (60, 9), (60, 13))
    wire(a, (141, R), (178.6, R), new=True)
    wire(a, (141, L), (157, L), new=True)
    block(a, 157, L - 7, 21.6, 14, '派车判据', '$P_b$ > 1.2 (%RH)²', new=True)
    wire(a, (167.8, L + 7), (167.8, 67), (25.5, 67), (25.5, L + 7), new=True, ls=EVENT)
    label(a, (30, 17.4, '开度 $u$', 'right'), (30, 21, '温度 $T$', 'right'), (30, 24.6, '室外气象 $d$', 'right'), (30, Y, '读数 $y_\\mathrm{m}$', 'right'), (0, L - 2.4, '实际湿度 $y$', 'left'),
          (95.5, 14.2, '灵敏度 $S$'), (82.4, R - 2.4, '预测值 $\\hat{y}$'), (106, R - 2.4, '模型残差'), (106, R + 2.6, '15 min 平均'), (62, L - 2.4, '小车测量值 $y_\\mathrm{r}$'),
          (106, L - 2.4, '偏差观测值 $m$'), (106, L + 2.6, '每次现场测量'), (95, 6.7, '系数修正'), (162, R - 2.4, '偏差估计 $\\hat{b}$，送控制回路'),
          (150.2, L - 2.4, '方差 $P_b$'), (95, 64.6, '派车指令'))
    for x, y, s in ((90.2, R - 1.9, '−'), (92, R + 4.4, '+'), (92, L - 4.2, '+'), (90.2, L + 1.9, '−')):
        a.text(x, y, s, ha='center', va='center')
    save(fig, 'estimator')


def drift():
    """传感器漂移对控制的影响，以及各种校正方法的效果、校准频次与能耗"""
    a, b = simulate([(middle_run(), k) for k in ('有偏差，不校正', '有偏差，联合校准')])
    z = int((a['RH'][2 * DAY:, 0] > RH_LIMIT + 0.5).mean(0).argmax())    # 取超限时间最长的分区
    V, hour = load('main.json'), (np.arange(14 * 24) + 0.5) / 24
    fig = canvas(181, 96)
    ax = panel(fig, 11, 6, 80, 33, 'a', '不校正', 10), panel(fig, 99, 6, 80, 33, 'b', '联合校准', 1)
    for c, L in zip(ax, (a, b)):
        rh, y = (L[k][:, 0, z].reshape(-1, 60).mean(1) for k in ('RH', 'read'))
        c.fill_between(hour, RH_LIMIT, rh, where=rh > RH_LIMIT, interpolate=True, color=LIGHT, lw=0)
        c.axhline(RH_LIMIT, **LINE)
        c.plot(hour, y, color=GOLD)
        c.plot(hour, rh, color=INK)
        c.set(xlim=(-0.25, 14), ylim=(80, 89), xticks=range(0, 15, 2), yticks=range(80, 90, 2), xlabel='时间/d')
    ax[0].set_ylabel('相对湿度/%')
    ax[1].set_yticklabels([])
    ax[0].text(0.05, RH_LIMIT + 0.15, f'上限 {RH_LIMIT:.0f} %', va='bottom')
    ax[0].text(7.6, 87.6, '实际湿度')
    ax[0].text(7.6, 82.6, '传感器读数', color=GOLD)
    ax[1].text(7.6, 83.9, '实际湿度')
    ax[1].text(7.6, 81.2, '传感器读数', color=GOLD)
    went = np.flatnonzero(np.diff((b['x'][:, 0] == ZONE_X[z]).astype(int), prepend=0) == 1) / DAY
    ax[1].plot(went, np.full(len(went), 87.6), ls='', marker='v', ms=3.4, mew=0, color=INK)
    ax[1].text(went[-1] + 0.3, 87.6, f'该分区现场校准 {len(went)} 次' + ('，均在前 2 天' if went[-1] < 2 else ''), va='center_baseline')

    names = {'有偏差，不校正': '不校正', '有偏差，不校正，设定值降至 78.5 %': '不校正，设定值降低 5.5 %RH', '有偏差，仅模型校正': '仅模型校正',
             '有偏差，每 12 h 定时校准': '每 12 h 定时校准', '有偏差，按需校准': '按需校准', '有偏差，联合校准': '联合校准'}
    c, d, e = panel(fig, 42, 53, 62, 34, 'c', out=41), panel(fig, 111, 53, 28, 34, 'd', out=1), panel(fig, 146, 53, 33, 34, 'e', out=1)
    c.set_xscale('symlog', linthresh=0.1, linscale=0.5)
    c.set(xlim=(-0.004, 100), xticks=[0, 0.1, 1, 10, 100], xticklabels=['0', '0.1', '1', '10', '100'], xlabel='湿度超限时间占比/%')
    c.set_xticks([k * 10.0 ** n for n in (-1, 0, 1) for k in range(2, 10)], minor=True)               # 仅对数部分有次刻度
    d.set(xlim=(0, 10.5), xticks=range(0, 11, 5), xlabel='校准频次/(次/d)')
    e.set(xlim=(-8, 36), xticks=range(0, 31, 10), xlabel='加热能耗增量/%')
    rows((c, d, e), list(names.values()), 5)
    good = np.array(V['无偏差，前馈 + PI']['heat'])
    for i, key in enumerate(names):
        color, r = PURPLE if i == 5 else GRAY, V[key]
        strip(c, np.array(r['over']), i, color)
        strip(e, 100 * (np.array(r['heat']) / good - 1), i, color)       # 相同种子对应相同天气，逐对比较
        n = np.mean(r['visits'])
        d.barh(i, n, 0.42, color=color)
        d.text(n + 0.35, i, f'{n:.1f}' if n else '0', va='center_baseline')
    e.axvline(0, color=GRAY, lw=0.6, zorder=1)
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
    """三种校准方法的对比：单次仿真中偏差估计的标准差，以及 4 种工况下校准频次与估计误差的关系"""
    seed = middle_run()
    with Pool(2) as p:
        old, new = p.map(spy, [(seed, 'need'), (seed, 'joint')])
    fig, z, t = canvas(181, 87), 1, np.arange(14 * DAY) / DAY
    a = panel(fig, 11, 6, 143, 28, 'a', '单个分区偏差估计的标准差', 10)
    for method, v, up in (('need', old, -0.03), ('joint', new, 0.03)):
        name, color, th = WAYS[method]['label'], WAYS[method]['color'], USE[method] ** 0.5
        a.plot(t[::5], v[::5, z], color=color, lw=0.8 if method == 'need' else 1.1)
        a.axhline(th, color=color, lw=0.6, ls=LINE['ls'], zorder=1)
        a.text(14.15, th + up, f'{name}阈值 {th:.2f}', color=color if up > 0 else '#6B6572', va='bottom' if up > 0 else 'top')
    a.set(xlim=(0, 14), ylim=(0, 2.1), xticks=range(0, 15, 2), yticks=[0, 0.5, 1, 1.5, 2], xlabel='时间/d', ylabel='标准差/%RH')
    D, names = load('innovation.json'), {'标称工况': '标称工况', '模型误差加倍': '模型误差加倍', '误差加倍，蒸腾规律失配': '模型误差加倍，规律失配', '误差加倍，蒸腾规律反向失配': '模型误差加倍，规律反向失配'}
    for k, (env, title) in enumerate(names.items()):
        c = panel(fig, 11 + 43 * k, 50, 39, 28, 'bcde'[k], title, 10 if k == 0 else 1)
        for method in WAYS:
            tradeoff(c, [r for r in D if r['env'] == env], method)
        c.set_xscale('log')
        c.set(xlim=(0.2, 14), ylim=(0.28, 0.84), xlabel='校准频次/(次/d)', yticks=[0.3, 0.4, 0.5, 0.6, 0.7, 0.8])
        c.set_xticks([0.25, 0.5, 1, 2, 4, 8], ['0.25', '0.5', '1', '2', '4', '8'])
        c.minorticks_off()
        if k:
            c.set_yticklabels([])
        else:
            c.set_ylabel('偏差估计误差/%RH')
            keys(c, *WAYS, loc='upper right', bbox_to_anchor=(1.03, 1.07))
    save(fig, 'joint')


def control():
    """前馈 + PI 与阈值开关、预测控制的对比"""
    seed, day = usual_day(14)
    old, new = simulate([(seed, k) for k in ('无偏差，阈值开关', '无偏差，前馈 + PI')])
    n, fig = 6 * 60, canvas(181, 93)
    t = np.arange(n) / 60
    H = (24, 24, 9, 9)
    lanes = (('T', '温度/℃', (15.3, 17.8), [15.5, 16, 16.5, 17]), ('RH', '相对湿度/%', (77, 87), [78, 81, 84, 87]),
             ('heat', '加热/%', (0, 100), [0, 100]), ('fan', '风机/%', (0, 100), [0, 100]))
    for j, (k, name, lim, ticks) in enumerate(lanes):
        ax = panel(fig, 12, 6 + sum(H[:j]) + 4 * j, 62, H[j], 'a' if j == 0 else '', '冬季夜间响应' if j == 0 else '', 11)
        for L, color, name_ in ((old, GOLD, '阈值开关'), (new, PURPLE, '前馈 + PI')):
            v = L[k][day * DAY:, 0, ZONE][:n]
            ax.plot(t, 100 * v if j > 1 else v, color=color, lw=0.8 if color == GOLD else 1.1, drawstyle='steps-post' if j > 1 else 'default', label=name_)
        ax.set(xlim=(0, 6), ylim=lim, xticks=range(7), yticks=ticks)
        ax.set_ylabel(name)
        ax.yaxis.set_label_coords(-0.125, 0.5)
        if j < 3:
            ax.set_xticklabels([])
        if j == 0:
            ax.axhline(T_LIMIT, **LINE)
            ax.text(6.08, T_LIMIT, f'下限 {T_LIMIT:.0f} ℃', va='center_baseline')
            ax.legend(loc='upper right', ncols=2, columnspacing=1.2, bbox_to_anchor=(1, 1.05))
        if j == 1:
            ax.axhline(RH_LIMIT, **LINE)
            ax.text(6.08, RH_LIMIT, f'上限 {RH_LIMIT:.0f} %', va='center_baseline')
    ax.set_xlabel('时刻/h')

    high, low = panel(fig, 100, 6, 46, 14, 'b', out=10), panel(fig, 100, 23, 46, 61)                                # 纵轴在 1 % 与 7 % 之间断开
    R = [r for r in load('mpc.json')['rows'] if r['env'] == '标称工况' and r['sky'] != '天气不变' and r['method'] != '原 PI']
    switch = run(FRESH[:24], faults=False, smart=False)                  # 与 mpc.py 使用相同的种子
    x, y = switch['heat'].mean(), switch['over'].mean()
    low.plot(x, y, color=GOLD, marker='D', ms=3.6, mew=0)
    low.text(x - 0.005, y, '阈值开关', color=GOLD, ha='right', va='center_baseline')
    for method, color, side in (('PI', PURPLE, 1), ('MPC', INK, -1)):
        r = sorted((r for r in R if r['method'] == method), key=lambda r: r['RH_set'])
        x, y = [np.mean(q['heat']) for q in r], [np.mean(q['over']) for q in r]
        look = dict(color=color, marker='o' if side > 0 else 's', ms=3.4, mfc=color if side > 0 else 'white', mew=0.8)
        low.plot(x[:3], y[:3], **look)
        high.plot(x[3:], y[3:], ls='', **look)
        for q, u, v in zip(r, x, y):
            left = side < 0 and q['RH_set'] > 84                         # 标注湿度设定值
            (low if v < 1 else high).annotate(f"{q['RH_set']:g} %", (u, v), (-4 if left else 4, 0), textcoords='offset points', color=color,
                                              ha='right' if left else 'left', va='center_baseline')
    low.text(1.184, 0.42, '前馈 + PI', color=PURPLE)
    low.text(1.174, 0.11, '预测控制', color=INK, ha='right')
    low.set(xlim=(1.12, 1.325), ylim=(-0.03, 1.05), xticks=[1.15, 1.2, 1.25, 1.3], yticks=[0, 0.2, 0.4, 0.6, 0.8, 1], xlabel='加热能耗/(kWh/(m²·d))')
    high.set(xlim=low.get_xlim(), ylim=(7, 15), xticks=[], yticks=[8, 11, 14])
    high.spines['bottom'].set_visible(False)
    low.set_ylabel('湿度超限时间占比/%')
    low.yaxis.set_label_coords(-0.145, 0.62)
    for ax, v in ((high, 0), (low, 1)):
        ax.plot([0], [v], transform=ax.transAxes, marker=[(-1, -0.5), (1, 0.5)], ms=5, color=INK, mew=0.6, clip_on=False)
    c = panel(fig, 160, 6, 20, 78, 'c', out=10)
    for x, method, color in ((0, 'PI', PURPLE), (1, 'MPC', INK)):
        v = np.array(next(r for r in R if r['method'] == method and r['RH_set'] == 84)['move_heat'])
        c.scatter(x + np.linspace(-0.16, 0.16, len(v)), v, 6, color=color, lw=0)
        c.plot([x - 0.28, x + 0.28], [v.mean()] * 2, color=INK, lw=1.2)
        c.text(x + 0.34, v.mean(), f'{v.mean():.2f}', va='center_baseline')
    c.set(xlim=(-0.5, 1.9), ylim=(0, 1.6), xticks=[0, 1], xticklabels=['前馈\n+ PI', '预测\n控制'], yticks=[0, 0.5, 1, 1.5], ylabel='加热开度累计变化量/h⁻¹')
    save(fig, 'control')


def day():
    """冬季与夏季典型日（由 usual_day 选取）。上部为温度、相对湿度与太阳辐射，下部为 8 种设备的开度，色块高度对应 0～100 %"""
    winter, summer = usual_day(14), usual_day(8, True)
    L = simulate([(winter[0], '无偏差，前馈 + PI'), (summer[0], '夏季，通风 + 喷雾 + 遮阳')])
    fig, t = canvas(181, 112), np.arange(DAY) / 60
    for j, (log, (_, d), title) in enumerate(zip(L, (winter, summer), ('冬季典型日', '夏季典型日'))):
        x, now, five = 16 + 80 * j, slice(d * DAY, (d + 1) * DAY), lambda v: v.reshape(-1, 5).mean(1).repeat(5)
        top = [panel(fig, x, y, 76, h, n, s, 15 if j == 0 else 1) for y, h, n, s in ((6, 20, 'ab'[j], title), (29, 18, '', ''), (50, 11, '', ''))]
        top[0].axhspan(T_LIMIT, T_HOT, color=LIGHT, lw=0)
        top[0].plot(t, log['To'][now, 0], color=GRAY)
        top[0].plot(t, log['T'][now, 0, ZONE], color=PURPLE)
        top[1].axhspan(60, RH_LIMIT, color=LIGHT, lw=0)
        top[1].plot(t, log['RH'][now, 0, ZONE], color=PURPLE)
        top[2].fill_between(t, five(log['G'][now, 0]), color=GOLD, lw=0)
        for a, lim, ticks, name in zip(top, ((-4, 40), (60, 102), (0, 760)), ([0, 16, 32], [70, 85, 100], [0, 400]), ('温度/℃', '相对湿度/%', '太阳辐射\n/(W/m²)')):
            a.set(xlim=(0, 24), ylim=lim, xticks=range(0, 25, 6), yticks=ticks, xticklabels=[])
            if j:
                a.set_yticklabels([])
            else:
                a.set_ylabel(name)
                a.yaxis.set_label_coords(-0.115, 0.5)
        for i, (k, name) in enumerate(GEAR.items()):
            a, v = panel(fig, x, 64.5 + 5.1 * i, 76, 3.7), log[k][now, 0, ZONE]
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
            elif i == 0:
                for y in (0, 1):
                    a.text(24.3, y, f'{100 * y:.0f} %', va='center_baseline', size=6.5)
        a.set_xlabel('时刻/h')
        for name, color, (u, v) in zip(('棚内', '室外'), (PURPLE, '#6B6572'), (((0.5, 18.6), (20.8, 10.5)), ((5.2, 28.5), (8.6, 20.5)))[j]):
            top[0].text(u, v, name, color=color)
        if j == 0:
            top[0].text(23.7, 27, f'允许 {T_LIMIT:.0f}～{T_HOT:.0f} ℃', ha='right')
            top[1].text(23.7, 62.5, f'允许 {RH_LIMIT:.0f} % 以下', ha='right')
    save(fig, 'day')


def ablation():
    """消融试验：逐项去除联合校准的组成部分"""
    D = [r for r in load('ablation.json') if r['env'] == '标称工况']
    names = ['完整方法', '现场测量不校准模型', '模型不校准', '不含光照调制项', '两次测量之间不用模型', '噪声方差不自适应']
    fig = canvas(181, 44)
    b, c, d = panel(fig, 33, 5, 45, 30, 'a', out=32), panel(fig, 83.5, 5, 45, 30, 'b', out=1), panel(fig, 134, 5, 45, 30, 'c', out=1)
    rows((b, c, d), names, 0)
    for i, k in enumerate(names):
        r = next(r for r in D if r['method'] == k)
        for ax, key in ((b, 'visits'), (c, 'err'), (d, 'over')):
            m, lo, hi = ci(r[key])
            ax.plot([lo, hi], [i, i], color=PURPLE if i == 0 else GRAY, lw=1.2, solid_capstyle='butt')
            ax.plot(m, i, 'o', ms=3.6, color=PURPLE if i == 0 else GRAY, mew=0, clip_on=False)
            ax.annotate(f'{m:.2f}', (hi, i), (3, 0), textcoords='offset points', va='center_baseline')
    b.set(xlim=(0, 8.4), xticks=[0, 2, 4, 6, 8], xlabel='校准频次/(次/d)')
    c.set(xlim=(0, 1.2), xticks=[0, 0.4, 0.8, 1.2], xlabel='偏差估计误差/%RH')
    d.set(xlim=(0, 14.5), xticks=[0, 4, 8, 12], xlabel='湿度超限时间占比/%')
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
        c = panel(fig, 11 + 88 * k, 51, 80, 28, 'cd'[k], name[:9], 10 if k == 0 else 1)
        for method in ('need', 'joint'):
            tradeoff(c, [r for r in D['car'] if r['data'] == year], method)
        c.set(xlim=(4, 17), ylim=(0.35, 0.84), yticks=[0.4, 0.5, 0.6, 0.7, 0.8], xticks=range(4, 17, 2), xlabel='校准频次/(次/d)')
        if k:
            a.set_yticklabels([])
            c.set_yticklabels([])
        else:
            a.set_ylabel('相对湿度/%')
            c.set_ylabel('偏差估计误差/%RH')
            a.legend(loc='upper left', ncols=2, columnspacing=1.2)
            keys(c, 'need', 'joint', loc='upper right')
    save(fig, 'reality')


def lane(ax, y, minutes, **kw):
    """绘制一条时间带，填充 minutes 中的分钟"""
    m = np.array(sorted(minutes))
    for part in np.split(m, np.flatnonzero(np.diff(m) > 1) + 1):
        ax.barh(y, len(part) / 60, 0.62, left=part[0] / 60, **(dict(color=PURPLE, lw=0) | kw))


def faults():
    """故障注入试验：QEMU 中的 ESP32 依次经历任务阻塞、网络中断与掉电（由 faults.py 记录）"""
    F, fig = load('faults.json'), canvas(181, 77)
    R = np.array(F['rows'])
    first, end = int(R[0, 0]), int(R[-1, 0])
    every, t = set(range(first, end)), R[:, 0] / 60
    a, b, c = panel(fig, 20, 9, 158, 22), panel(fig, 20, 35, 158, 13), panel(fig, 20, 52, 158, 16)
    for name, y in zip('abc', (9, 35, 52)):
        fig.text(1 / 181, 1 - (y + 1.4) / 77, name, weight='bold', size=8)
    a.plot(t, R[:, 1:5], color=PURPLE, lw=0.7)
    a.axhline(RH_LIMIT, **LINE)
    a.set(ylim=(80, 86), yticks=[80, 82, 84, 86], ylabel='各分区\n实际湿度/%')
    a.text(end / 60 - 0.02, RH_LIMIT + 0.12, f'上限 {RH_LIMIT:.0f} %', ha='right', va='bottom')
    b.plot(t, 100 * R[:, 5], color=GOLD, label='加热')
    b.plot(t, 100 * R[:, 6], color=INK, lw=0.8, label='风机')
    b.set(ylim=(0, 90), yticks=[0, 40, 80], ylabel='平均\n开度/%')
    b.legend(loc='upper right', ncols=2, columnspacing=1.2, bbox_to_anchor=(1, 1.08))
    lane(c, 0, every - set(F['dead']))
    lane(c, 1, every - set(range(F['cut'], F['back'])))
    lane(c, 2, F['live'])
    lane(c, 2, F['late'], color=None, fc=TINT, ec=PURPLE, hatch='/////')
    c.set(ylim=(2.6, -0.6), yticks=range(3), yticklabels=['控制器', 'MQTT 服务器', '收到的数据'], xlabel='仿真时刻')
    c.tick_params(axis='y', length=0)
    c.spines['left'].set_visible(False)
    c.text((F['cut'] + F['off']) / 120, 2, '恢复后续传', ha='center', va='center_baseline', size=6.5, bbox=dict(fc=TINT, ec='none', pad=1))
    stuck = [s for s in sorted(F['dead']) if s % 90 == 0]
    marks = [(stuck[0], '任务阻塞\n看门狗复位'), (F['cut'], '网络中断\n本地控制持续'), (F['off'], f"掉电 {F['dark']} min\n上电后恢复控制"), (stuck[1], '任务阻塞\n看门狗复位'),
             (F['back'], f"网络恢复\n续传 {len(F['late'])} min 的数据")]
    for x, text in marks:
        for ax in (a, b, c):
            ax.axvline(x / 60, color=GRAY, lw=0.6, ls=(0, (1, 1.5)), zorder=0)
        a.annotate(text, (x / 60, 86), (0, 4), textcoords='offset points', ha='center', va='bottom', size=6.5, linespacing=1.25)
    ticks = np.arange(np.ceil(first / 30), end / 30 + 0.01) / 2
    for ax in (a, b, c):
        ax.set(xlim=(first / 60, end / 60), xticks=ticks)
        ax.set_xticklabels([f'{int(x)}:{int(x % 1 * 60):02d}' for x in ticks] if ax is c else [])
    for ax in (a, b):
        ax.yaxis.set_label_coords(-0.045, 0.5)
    save(fig, 'faults')


FIGURES = dict(system=system, loop=loop, estimator=estimator, drift=drift, joint=joint, control=control, day=day, ablation=ablation, reality=reality, faults=faults)

if __name__ == '__main__':
    for name in sys.argv[1:] or FIGURES:
        FIGURES[name]()
        print(f'已绘制 {name}', flush=True)
