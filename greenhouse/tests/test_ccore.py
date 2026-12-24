"""固件 C 控制代码的电脑端测试，未安装 C 编译器时跳过。运行：python -m pytest tests/test_ccore.py -q"""
import ctypes as ct
import numpy as np
import pytest
import ccore
import export_c
from ccore import CCar, CControl, CHECK, CHECK_SAVED, CTRL, CTRL_SAVED, SAMPLE, ptr, shadow
from params import *
from plant import Plant
from sim import run

try:
    L = ccore.lib()
except RuntimeError as e:
    pytest.skip(str(e), allow_module_level=True)
from pc import Loop

HEAT = DEV.index('heat')


def test_header_is_up_to_date():
    """头文件与 params.py 一致。修改参数后未重新生成头文件时，本测试失败"""
    assert export_c.OUT.read_text(encoding='utf-8') == export_c.text()


@pytest.mark.parametrize('kw', [dict(days=5, skip=1), dict(days=4, skip=1, summer=True)], ids=['冬季', '夏季'])
def test_same_as_python(kw):
    """以相同状态为起点，逐步开度差值小于 0.001，报警完全一致，派车决策最多 2 次不一致"""
    g = shadow([1, 2], **kw)
    assert g['u'].max() < 1e-3 and g['b'] < 2e-3 and g['bc'] < 0.05
    assert g['alarm'] == 0 and g['go'] <= 2 and g['trips'] > 5


def test_c_controls_the_house():
    """由 C 版执行闭环控制、读数按寄存器精度取整时，各项指标与 Python 版接近"""
    a, b = run([3, 4], days=5, fix='joint'), run([3, 4], days=5, control=CControl, fix=CCar)
    assert np.abs(b['heat'] / a['heat'] - 1).max() < 0.01
    assert np.abs(b['over'] - a['over']).max() < 1 and np.abs(b['visits'] - a['visits']).max() < 0.7


# ---- 以下为实际控制器特有的工况 ----
@pytest.fixture
def loop():
    q = Loop(Plant(8, days=4, faults=False))
    q.run(300)
    assert not q.events('doubt')
    return q


def test_unreadable_zone_keeps_its_devices(loop):
    """2 区通信中断 3 小时：该区设备保持原开度，其他分区正常调节；通信恢复后无误报警，控制正常"""
    before = loop.m.c['u'][0].copy()
    loop.slaves.mute[2] = 480
    loop.run(180)
    assert [(t, z) for t, z, _ in loop.events('lost')] == [(302, 2)]     # 连续 3 次读取失败判定为通信中断
    u = loop.m.c['u'][0]
    assert np.array_equal(u[1], before[1]) and np.abs(u[[0, 2, 3], HEAT] - before[[0, 2, 3], HEAT]).min() > 0.01
    rh = loop.run(240)
    assert [(t, z) for t, z, _ in loop.events('found')] == [(480, 2)]
    assert not loop.events('doubt') and np.abs(rh[-60:, 1] - 84).max() < 2


def test_saved_state_survives_power_loss(loop):
    """掉电 3 小时：设定值、偏差估计和模型系数均保留，估计的方差相应增大；恢复运行后无误报警"""
    m = loop.m
    m.c['plan'][0, 0], m.k['b'] = (0, 17, 82), [0.5, -0.5, 1, 0]
    m.c['manual'][0, 3, 6], m.c['until'][0, 3, 6] = 0, loop.p.t + 1000
    L.gh_plan_use(ptr(m.c), 0)
    s = np.zeros(1, CTRL_SAVED), np.zeros(1, CHECK_SAVED)
    L.gh_ctrl_save(ptr(m.c), ptr(s[0]))
    L.gh_check_save(ptr(m.k), ptr(s[1]))
    old = m.c.copy(), m.k.copy()
    for _ in range(180):                                                 # 控制器停止运行，设备保持原开度
        loop.p.step(loop.slaves.u)
    m.c[:], m.k[:] = np.zeros(1, CTRL), np.zeros(1, CHECK)
    assert L.gh_ctrl_load(ptr(m.c), ptr(s[0])) and L.gh_check_load(ptr(m.k), ptr(s[1]))
    for x in ('plan', 'slots', 'T_set', 'RH_set', 'light', 'manual', 'until', 'I'):
        assert np.array_equal(m.c[x], old[0][x]), x
    for x in ('b', 'bc', 'coef', 'P', 'C', 'mean', 'var', 'usual', 'seen'):
        assert np.array_equal(m.k[x], old[1][x]), x
    loop.run(1)
    assert m.k['C'][0, 0, 0, 0] == pytest.approx(old[1]['C'][0, 0, 0, 0] + 0.9 / 720 * 182, rel=1e-3)
    rh = loop.run(300)
    assert not loop.events('doubt') and np.abs(rh[-60:, 1] - 82).max() < 2


@pytest.mark.parametrize('bad', [('version', 9), ('slots', 0), ('slots', 7), ('I', np.nan), ('b', np.nan), ('C', np.inf)])
def test_broken_saved_state_is_refused(loop, bad):
    """Flash 数据损坏时拒绝加载，当前状态不变"""
    for part, save, load, form in ((loop.m.c, L.gh_ctrl_save, L.gh_ctrl_load, CTRL_SAVED), (loop.m.k, L.gh_check_save, L.gh_check_load, CHECK_SAVED)):
        if bad[0] in form.names:
            s, before = np.zeros(1, form), part.tobytes()
            save(ptr(part), ptr(s))
            assert load(ptr(part.copy()), ptr(s))
            s[bad[0]] = bad[1]
            assert not load(ptr(part), ptr(s)) and before == part.tobytes()


def test_manual_and_back_without_a_jump(loop):
    """手动模式下各类设备均执行手动开度；恢复自动控制后，加热开度由手动值平滑过渡，无跳变"""
    c = loop.m.c
    for d in range(8):
        c['manual'][0, 0, d] = 0.6
        loop.run(1)
        assert loop.slaves.u[0, d] == pytest.approx(0.6) and loop.slaves.u[1, d] != pytest.approx(0.6)
        c['manual'][0, 0, d] = -1
    c['manual'][0, 0, HEAT] = 0.6
    loop.run(30)
    c['manual'][0, 0, HEAT] = -1
    loop.run(1)
    assert abs(c['u'][0, 0, HEAT] - 0.6) < 0.05


def test_missed_minutes(loop):
    """控制周期缺失数分钟：按实际间隔补算，无误报警，控制正常"""
    for _ in range(100):
        loop.run(1)
        loop.p.step(loop.slaves.u)
        loop.p.step(loop.slaves.u)
    assert not loop.events('doubt') and np.abs(loop.p.truth['RH'] - 84).max() < 2.5


def test_plan_follows_the_clock():
    """白天 18 ℃、夜间 14 ℃：按时切换，首个时段之前沿用前一日最后一个时段；湿度始终满足要求"""
    q = Loop(Plant(8, days=4, faults=False))
    q.m.c['plan'][0, :2], q.m.c['slots'] = [(420, 18, 84), (1140, 14, 84)], 2
    seen, T = [], []
    rh = q.run(2 * DAY, watch=lambda t: (seen.append(q.state()['set']['T']), T.append(q.p.truth['T'].copy())))
    m, T, seen = np.arange(2 * DAY) % DAY, np.array(T), np.array(seen)
    assert (seen == np.where((m >= 420) & (m < 1140), 18, 14)).all()
    late = np.arange(2 * DAY) > DAY
    assert np.abs(T[late & (m > 540) & (m < 600)].mean() - 18) < 0.5 and T[late & (m < 400)].mean() == pytest.approx(14, abs=0.3)
    assert (rh[late] > 85).mean() < 0.01 and rh[late].max() < 87


@pytest.mark.parametrize('plan', [[], [(0, 9, 84)], [(0, 26, 84)], [(0, 16, 59)], [(0, 16, np.nan)], [(0, 16, 84), (0, 17, 84)], [(600, 16, 84), (0, 17, 84)], [(1440, 16, 84)]])
def test_wrong_plan(plan):
    p = np.zeros(6, ccore.SLOT)
    p[:len(plan)] = plan
    assert L.gh_plan_wrong(ptr(p), len(plan)).decode()
    good = np.array([(0, 10, 60), (720, 25, 90)], ccore.SLOT)
    assert L.gh_plan_wrong(ptr(good), 2) is None and L.gh_plan_wrong(ptr(good), 7).decode()


def test_manual_ends_on_time(loop):
    """手动 30 分钟，到期恢复自动控制；不限时的保持手动；分区通信中断不影响到期"""
    c, t = loop.m.c, loop.p.t
    c['manual'][0, :, 6], c['until'][0, 0, 6], c['until'][0, 1, 6] = 1, t + 30, t + 30
    loop.slaves.mute[2] = t + 60
    loop.run(30)
    assert loop.state()['zones'][0]['left'][6] == 1 and (loop.slaves.u[[0, 2, 3], 6] == 1).all()
    loop.run(1)
    s = loop.state()['zones']
    assert [z['manual'] for z in s] == [0, 0, 64, 64] and s[0]['left'][6] == 0 and loop.slaves.u[0, 6] == 0 and loop.slaves.u[2, 6] == 1


def test_timer_after_the_clock_went_back(loop):
    """时间回退导致剩余时间超过一天时，恢复自动控制，避免设备长期处于手动模式"""
    c = loop.m.c
    c['manual'][0, 0, 0], c['until'][0, 0, 0] = 1, loop.p.t + 5000
    loop.run(1)
    assert c['manual'][0, 0, 0] == -1 and c['until'][0, 0, 0] == 0


def test_guard_overrules_the_hand(loop):
    """手动将加热全开、风机和侧窗全关：达到 35 ℃ 时安全保护动作，降至 33 ℃ 以下时解除，温度不会持续上升"""
    c = loop.m.c
    c['manual'][0][:, [0, 1, 2]] = 1, 0, 0
    T, on = [], []
    loop.run(900, watch=lambda t: (T.append(loop.p.truth['T'][1]), on.append(loop.state()['zones'][1]['guard'])))
    T, on, u = np.array(T), np.array(on), c['u'][0, 1]
    assert 34 < T.max() < 36.5 and on.any() and not on.all() and (np.diff(on) < 0).sum() >= 2
    c['guard'][0, 1] = 0
    loop.p.house.T[0, 1] = 36
    loop.p.look()
    loop.run(1)
    assert u[[0, 1, 2, 6]].tolist() == [0, 1, 1, 0]
    loop.p.house.T[0, 1] = 4
    loop.p.look()
    loop.run(1)
    assert c['guard'][0, 1] == -1 and u[[0, 1, 2]].tolist() == [1, 0, 0]


def test_broken_sensor_follows_its_neighbour(loop):
    """2 区传感器故障但设备仍可控：先保持原开度，30 分钟后跟随相邻分区；期间手动控制仍有效"""
    c, p, look = loop.m.c, loop.p, loop.p.look

    def broken():
        r = look()
        p.read['T'], p.read['RH'] = p.read['T'].copy(), p.read['RH'].copy()
        p.read['T'][1], p.read['RH'][1] = 0, 0
        return r
    p.look = broken
    broken()
    before = c['u'][0, 1].copy()
    loop.run(30)
    assert np.abs(loop.slaves.u[1] - before).max() < 1e-4 and loop.events('lost')[0][1] == 2
    loop.run(60)
    assert np.array_equal(loop.slaves.u[1], loop.slaves.u[0]) and np.abs(p.truth['RH'][1] - 84) < 4
    c['manual'][0, 1, HEAT] = 0
    loop.run(1)
    assert loop.slaves.u[1, HEAT] == 0


@pytest.mark.parametrize('bad', [dict(T=-40), dict(RH=0), dict(CO2=0), dict(T=0, RH=0, CO2=0, soil=0), dict(T=-0.01, RH=655.35, CO2=6553.5, soil=655.35), dict(T=np.nan)])
def test_impossible_readings_count_as_lost(loop, bad):
    """传感器故障导致读数超出量程：按读取失败处理，不参与控制，设备保持原开度"""
    r = np.array([(16, 84, 800, 75)], SAMPLE['zone'].base)
    assert L.gh_sane(ptr(r))
    for k, v in bad.items():
        r[k] = v
    assert not L.gh_sane(ptr(r))


@pytest.mark.parametrize('t', [2000, 10])
def test_clock_jumps(loop, t):
    """时间大幅前跳或回退（仿真重新启动）：模型重新初始化，无误报警，计算结果保持有限"""
    loop.p.t = t
    loop.run(200)
    k = loop.m.k[0]
    assert not loop.events('doubt') and np.isfinite(k['C']).all() and np.linalg.eigvalsh(k['C']).min() > -1e-6
    assert all(np.isfinite(loop.m.c[x]).all() for x in ('u', 'I', 'light'))


def test_learned_is_dropped_when_time_goes_back(loop):
    """时间回退表明仿真已重新启动：偏差估计清零，用户修改的设定值保留"""
    k, c = loop.m.k, loop.m.c
    k['b'][0], c['plan'][0, 0] = 3, (0, 16.1, 80)
    loop.run(1)
    assert np.abs(k['b'][0]).min() > 2
    loop.p.t = 10
    loop.run(1)
    assert (k['b'][0] == 0).all() and k['C'][0, :, 0, 0] == pytest.approx(4, abs=0.01) and c['RH_set'][0] == 80


def test_car_that_never_answers():
    """派车后始终无结果：40 分钟后判定超时，间隔 15 分钟再次派车，调度不会停滞；小车离线时不派车"""
    q = Loop(Plant(8, days=4, faults=False))
    q.p.car.go = lambda *a: None
    q.run(400)
    trips = [t for t, z in q.goals() if z]
    assert len(trips) >= 5 and all(b - a >= 55 for a, b in zip(trips, trips[1:]))
    q.run(200, car=False)
    assert [t for t, z in q.goals() if z][-1] < 401 and len(q.events('late')) >= 4


def test_asked_zone_is_visited_first(loop):
    """用户请求校准 4 区：下一次派车即前往 4 区，完成后清除该请求"""
    loop.log.clear()
    loop.m.k['asked'] = 0b1000
    loop.run(15)
    assert loop.events('check')[0][1] == 4 and loop.m.k['asked'][0] == 0


# ---- Modbus 帧 ----
@pytest.mark.parametrize('body,crc', [('01030000000A', 'C5CD'), ('1103006B0003', '7687'), ('313233343536373839', '374B')])
def test_crc_known_values(body, crc):
    """与公开算例对照：前两个为 Modbus 资料中的常用请求，最后一个为 CRC-16/MODBUS 的标准校验值"""
    b = bytes.fromhex(body)
    assert L.mb_crc16(b, len(b)).to_bytes(2, 'little').hex().upper() == crc


def test_parse_refuses_wrong_answers():
    """响应过短、CRC 错误、地址或功能码不符、长度不符时，均不视为有效读数"""
    def seal(h):
        b = bytes.fromhex(h)
        return b + L.mb_crc16(b, len(b)).to_bytes(2, 'little')
    v = (ct.c_uint16 * 4)()

    def parse(f):
        return L.mb_parse_read(f, len(f), 1, 4, 2, v)
    good = seal('010404 0010 0020'.replace(' ', ''))
    assert parse(good) == 0 and v[:2] == [16, 32]
    assert parse(good[:-1]) == -1 and parse(b'') == -1 and parse(good[:4] + b'\x99' + good[5:]) == -2
    assert parse(seal('02040400100020')) == -3 and parse(seal('01030400100020')) == -3 and parse(seal('01040200100020')) == -3
    assert parse(seal('018402')) == 2 and parse(seal('018400')) == -3
