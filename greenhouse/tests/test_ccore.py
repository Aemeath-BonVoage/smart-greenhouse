"""固件 C 控制代码的电脑端测试，未安装 C 编译器时跳过。运行：python -m pytest tests/test_ccore.py -q"""
import ctypes as ct
import numpy as np
import pytest
import ccore
import export_c
from ccore import CCar, CControl, CHECK, CHECK_SAVED, CTRL, CTRL_SAVED, SAMPLE, ptr, shadow
from params import *
from plant import Plant, Slaves, tidy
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


@pytest.mark.parametrize('minutes', [2, 180])
def test_saved_state_survives_power_loss(loop, minutes):
    """掉电 2 min 和 3 h：设定值、偏差估计和模型系数均保留，估计的方差相应增大；停机 3 min 以上时逐区校准。恢复运行后无误报警"""
    m = loop.m
    m.c['plan'][0, 0], m.k['b'] = (0, 17, 82), [0.5, -0.5, 1, 0]
    m.c['manual'][0, 3, 6], m.c['until'][0, 3, 6] = 0, loop.p.t + 1000
    L.gh_plan_use(ptr(m.c), 0)
    s = np.zeros(1, CTRL_SAVED), np.zeros(1, CHECK_SAVED)
    L.gh_ctrl_save(ptr(m.c), ptr(s[0]))
    L.gh_check_save(ptr(m.k), ptr(s[1]))
    old = m.c.copy(), m.k.copy()
    for _ in range(minutes):                                             # 控制器停止运行，设备保持原开度
        loop.p.step(loop.slaves.u)
    m.c[:], m.k[:] = np.zeros(1, CTRL), np.zeros(1, CHECK)
    assert L.gh_ctrl_load(ptr(m.c), ptr(s[0])) and L.gh_check_load(ptr(m.k), ptr(s[1]))
    for x in ('plan', 'slots', 'T_set', 'RH_set', 'light', 'manual', 'until', 'I'):
        assert np.array_equal(m.c[x], old[0][x]), x
    for x in ('b', 'bc', 'coef', 'P', 'C', 'mean', 'var', 'usual', 'seen'):
        assert np.array_equal(m.k[x], old[1][x]), x
    loop.run(1)
    C = 10 if minutes > 3 else old[1]['C'][0, :, 0, 0]
    assert m.k['C'][0, :, 0, 0] == pytest.approx(C + 0.9 / 720 * (minutes + 2), rel=1e-3)
    loop.log.clear()
    rh = loop.run(300)
    assert not loop.events('doubt') and np.abs(rh[-60:, 1] - 82).max() < 2
    assert sorted(z for _, z, _ in loop.events('check')) == ([1, 2, 3, 4] if minutes > 3 else [])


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


# ---- 更换传感器与通信中断后的校准 ----
def off(loop, z):
    """z 区（1～4）偏差估计的误差，%RH，以小车传感器为基准"""
    p = loop.p
    return abs(loop.m.k['b'][0, z - 1] - (p.sensors.bias(p.i)[0, 0, z - 1] + p.shift[z - 1] - p.car.own[0]))


def calibrated(loop, z, bias):
    """使 z 区传感器偏差为 bias，并由用户请求校准 3 次，此后估计的方差较小"""
    loop.p.shift[z - 1] = bias
    for _ in range(3):
        loop.m.k['asked'] = 1 << z - 1
        loop.run(15)
    assert off(loop, z) < 1 and loop.m.k['C'][0, z - 1, 0, 0] < 0.2
    loop.log.clear()


def cut(loop, minutes):
    """控制器停止读取总线 minutes 分钟，设备保持原开度，小车照常运行"""
    for _ in range(minutes):
        r = loop.p.step(loop.slaves.u)
        loop.result = tidy(r) if r else loop.result


def reboot(loop, minutes=0):
    """控制器掉电，minutes 分钟后重新启动"""
    s, m = np.zeros(1, CHECK_SAVED), loop.m
    L.gh_check_save(ptr(m.k), ptr(s))
    cut(loop, minutes)
    m.k[:], loop.result = np.zeros(1, CHECK), None
    assert L.gh_check_load(ptr(m.k), ptr(s))


@pytest.mark.parametrize('zone', [1, 2, 3, 4])
@pytest.mark.parametrize('minutes', [4, 5, 25])
def test_replaced_sensor_is_calibrated(loop, zone, minutes):
    """更换传感器：中断 3 min 以上，恢复后立即派车，一次校准即修正到位；期间该区标记为待校准，不产生突变事件"""
    calibrated(loop, zone, 6)
    loop.p.shift[zone - 1], loop.slaves.mute[zone] = 0.8, loop.p.t + minutes
    loop.run(minutes + 1)
    t = loop.p.t - 1
    assert loop.events('found')[0][:2] == (t, zone) and loop.goals()[-1] == (t, zone) and loop.state()['zones'][zone - 1]['doubt'] == 1
    loop.run(60)
    (at, z, d), = loop.events('check')
    assert z == zone and at - t < 10 and abs(d['after'] - d['rh']) < 0.2 and not loop.events('doubt')
    assert off(loop, zone) < 1 and loop.state()['zones'][zone - 1]['doubt'] == 0


@pytest.mark.parametrize('minutes', [1, 2])
def test_quick_replacement_counts_as_a_jump(loop, minutes):
    """中断仅 1～2 min：不判定为通信中断，由突变检测发现后派车校准"""
    calibrated(loop, 3, 6)
    loop.p.shift[2], loop.slaves.mute[3] = 0.8, loop.p.t + minutes
    loop.run(25)
    assert not loop.events('lost') and [z for _, z, _ in loop.events('doubt')] == [3] and [z for _, z, _ in loop.events('check')] == [3]
    assert off(loop, 3) < 1


def test_normal_sensor_after_interruption(loop):
    """传感器未更换：恢复后仅校准一次，偏差估计基本不变"""
    calibrated(loop, 3, 2)
    before = loop.m.k['b'][0, 2]
    loop.slaves.mute[3] = loop.p.t + 20
    loop.run(120)
    assert [z for _, z, _ in loop.events('check')] == [3] and not loop.events('doubt') and abs(loop.m.k['b'][0, 2] - before) < 1.2


def test_whole_bus_interruption(loop):
    """总线整体中断：恢复后逐区校准"""
    for minutes in (10, 90):
        loop.log.clear()
        cut(loop, minutes)
        loop.run(90)
        assert sorted(z for _, z, _ in loop.events('check')) == [1, 2, 3, 4]


def test_result_from_before_the_interruption(loop):
    """2 区测量期间总线整体中断，并在此期间更换传感器：中断前的测量结果不予采用，恢复后重新校准"""
    calibrated(loop, 2, 6)
    loop.m.k['asked'] = 0b10
    loop.run(1)
    loop.run(loop.p.car.job['done'] - loop.p.t - 1)
    loop.p.shift[1] = 0.8
    cut(loop, 10)
    assert loop.result
    loop.run(60)
    assert sorted(z for _, z, _ in loop.events('check')) == [1, 2, 3, 4] and off(loop, 2) < 1


def test_replaced_while_power_is_off(loop):
    """控制器断电 10 min，期间更换传感器：启动 30 min 后逐区校准"""
    calibrated(loop, 2, 7)
    loop.p.shift[1] = 0.8
    reboot(loop, 10)
    loop.run(70)
    assert sorted(z for _, z, _ in loop.events('check')) == [1, 2, 3, 4] and off(loop, 2) < 1


@pytest.mark.parametrize('down, silent, again', [(0, 1, 0), (1, 1, 0), (2, 2, 0), (0, 4, 4)])
def test_sensors_ready_after_the_controller(loop, down, silent, again):
    """短暂掉电后传感器晚于控制器就绪：开机后 1～2 min 无读数不判定为通信中断，不重新校准；3 min 以上时逐区校准"""
    for z in (1, 2, 3, 4):
        calibrated(loop, z, z)
    reboot(loop, down)
    loop.slaves.mute = dict.fromkeys((1, 2, 3, 4), loop.p.t + silent)
    loop.run(silent + 1)
    assert sum(z['doubt'] for z in loop.state()['zones']) == again
    loop.run(70)
    assert len(loop.events('check')) == again and not loop.events('doubt')


@pytest.mark.parametrize('seed', [1, 7])
@pytest.mark.parametrize('silent', [0, 1, 2])
def test_first_start_calibrates_each_zone_once(seed, silent):
    """首次启动时没有已保存的数据，传感器晚 1～2 min 就绪：各分区仅校准一次"""
    q = Loop(Plant(seed, days=3, faults=False))
    q.slaves.mute = dict.fromkeys((1, 2, 3, 4), q.p.t + silent)
    q.run(160)
    assert sorted(z for _, z, _ in q.events('check')) == [1, 2, 3, 4]


def test_loose_contact_does_not_wear_the_car(loop):
    """2 区接触不良，每 20 min 中断 4 min，持续 12 h：小车不反复前往；通信稳定 30 min 后校准一次"""
    for _ in range(36):
        loop.slaves.mute[2] = loop.p.t + 4
        loop.run(20)
    assert sum(z == 2 for _, z in loop.goals()) <= 2 and len(loop.events('found')) == 36
    end = loop.p.t
    loop.run(30)
    assert any(t >= end and z == 2 for t, z, _ in loop.events('check')) and loop.state()['zones'][1]['doubt'] == 0


@pytest.mark.parametrize('wait', [3, 10, 25, 40])
@pytest.mark.parametrize('case', ['启动', '更换', '中断', '突变'])
def test_jump_while_alarms_are_held(loop, case, wait):
    """启动、更换传感器、总线中断或突变报警后的抑制期内，偏差再次突变：抑制期结束时由残差核对发现，重新校准"""
    calibrated(loop, 2, 1)
    if case == '启动':
        reboot(loop, 1)
    elif case == '更换':
        loop.p.shift[1], loop.slaves.mute[2] = 0.8, loop.p.t + 5
        loop.run(5)
    elif case == '中断':
        cut(loop, 10)
    else:
        loop.p.shift[1] += 4
    loop.run(wait)
    loop.p.shift[1] += 7
    loop.run(65)
    assert off(loop, 2) < (3 if wait == 3 else 1.5)                      # 等待 3 min 时突变可能落在测量时段内，剩余误差接近检测界限


@pytest.mark.parametrize('wait', [3, 10, 25, 34])
@pytest.mark.parametrize('case', ['更换', '停机'])
def test_drop_after_the_model_restarts(loop, case, wait):
    """中断 15 min 以上或停机后，模型由读数重新起算，初期残差偏低并不表示湿度降低：校准后偏差再向下突变，抑制期结束时同样重新校准"""
    calibrated(loop, 2, -6)
    loop.p.shift[1] = 0.8
    if case == '更换':
        loop.slaves.mute[2] = loop.p.t + 20
        loop.run(20)
    else:
        reboot(loop, 20)
        loop.run(30)
    while not any(z == 2 for _, z, _ in loop.events('check')):
        loop.run(1)
    loop.run(wait)
    loop.p.shift[1] -= 5
    loop.run(65)
    assert off(loop, 2) < 1.5


@pytest.mark.parametrize('silent', [14, 15, 16])
def test_jump_after_a_zone_comes_back_late(loop, silent):
    """重启后 2 区较晚恢复通信，校准时正在洒水，随后偏差突变：抑制期结束时同样重新校准"""
    calibrated(loop, 2, 1)
    reboot(loop, 1)
    loop.slaves.mute[2] = loop.p.t + silent
    loop.run(19)
    loop.p.play('splash', 2, 20)
    loop.run(24)
    assert 2 in [z for _, z, _ in loop.events('check')]
    loop.p.shift[1] += 7
    loop.run(60)
    assert off(loop, 2) < 1.5


@pytest.mark.parametrize('kind,minutes,alarms', [('door', 60, 2), ('splash', 20, 1)])
def test_real_change_is_checked_once(loop, kind, minutes, alarms):
    """湿度的实际变化：每次报警仅校准一次，抑制期结束时不重复派车。开门 1 h，开门和关门各报警一次；洒水 20 min，报警一次"""
    calibrated(loop, 2, 1)
    loop.p.play(kind, 2, minutes)
    loop.run(150)
    assert [z for _, z, _ in loop.events('doubt')] == [2] * alarms and [z for _, z, _ in loop.events('check')] == [2] * alarms and off(loop, 2) < 1


@pytest.mark.parametrize('first', [6, 1])
def test_replaced_soon_after_an_interruption(loop, first):
    """通信中断恢复后不久更换传感器：残差表明传感器已改变，无需等待通信稳定。first 为中断前的偏差，取 1 时表示中断期间已更换过一次"""
    calibrated(loop, 2, first)
    loop.p.shift[1], loop.slaves.mute[2] = 6, loop.p.t + 20
    loop.run(40)
    loop.log.clear()
    loop.p.shift[1], loop.slaves.mute[2] = 0.8, loop.p.t + 5
    loop.run(22)
    assert [z for _, z, _ in loop.events('check')] == [2] and off(loop, 2) < 1


def test_reading_at_its_limit(loop):
    """传感器偏高 9 %RH，洒水后读数达到上限 100 %RH：期间的测量结果不改变偏差估计，离开上限后重新校准"""
    calibrated(loop, 2, 9)
    loop.slaves.act('splash', 2, 25)
    top = 0
    while loop.p.read['RH'][1] < 100:
        loop.run(1)
    loop.m.k['asked'] = 0b10
    for _ in range(120):
        top += loop.p.read['RH'][1] >= 100
        loop.run(1)
        assert off(loop, 2) < 1.5
    assert top > 5 and sum(z == 2 for _, z in loop.goals()) == 2 and [z for _, z, _ in loop.events('check')] == [2]
    assert loop.state()['zones'][1]['doubt'] == 0


def test_restart_while_reading_is_at_its_limit():
    """夏季夜间读数处于上限时控制器重启：残差偏低由读数受限引起，抑制期结束时不视为偏差突变"""
    loop = Loop(Plant(3, days=6, faults=False, summer=True))
    loop.p.shift[:] = 9
    loop.run(2 * DAY + 59)
    reboot(loop, 1)
    loop.log.clear()
    loop.run(60)
    assert np.mean(loop.p.read['RH']) >= 100 and not any(z for _, z in loop.goals()) and not any(z['doubt'] for z in loop.state()['zones'])


def test_reading_stuck_at_its_limit(loop, monkeypatch):
    """传感器受潮，读数固定为 100 %RH：小车立即前往核实，偏差估计为读数与实测值之差，此后每 12 h 复测一次；读数恢复后重新校准"""
    calibrated(loop, 2, 1)
    inputs, wet = Slaves.inputs, {2}

    def read(self, a):
        b = inputs(self, a)
        return b[:2] + (10000).to_bytes(2, 'big') + b[4:] if a in wet else b
    monkeypatch.setattr(Slaves, 'inputs', read)
    t = loop.p.t
    loop.run(30)
    (at, z, d), = loop.events('check')
    assert z == 2 and at - t < 12 and d['after'] == pytest.approx(d['rh'], abs=0.5) and d['rh'] > 10
    loop.run(DAY)
    assert 1 <= sum(z == 2 for _, z, _ in loop.events('check')) - 1 <= 2
    wet.clear()
    loop.run(60)
    assert off(loop, 2) < 1 and loop.state()['zones'][1]['doubt'] == 0


@pytest.mark.parametrize('car', [True, False], ids=['小车在线', '小车离线'])
def test_unnoticed_change_is_fixed_by_one_calibration(loop, car):
    """控制器重启时传感器偏差改变，停机不足 3 min，抑制期结束前无法察觉：用户派车校准一次即修正到位。小车离线时由模型逐步修正，1 天后误差由 6.8 %RH 降至 4 %RH 以下"""
    calibrated(loop, 2, -6)
    reboot(loop)
    loop.p.shift[1] = 0.8
    if car:
        loop.run(2)
        loop.m.k['asked'] = 0b10
        loop.run(12)                                                     # 用户请求的校准不受启动后 30 min 内不派车的限制
        assert [z for _, z, _ in loop.events('check')] == [2] and off(loop, 2) < 1
    else:
        loop.slaves.mute[2] = loop.p.t + 5
        loop.run(DAY, car=False)
        assert not loop.goals() and off(loop, 2) < 4


def test_silent_zone_does_not_hold_the_car(loop):
    """2 区突变后通信中断 4 h：小车不前往该区，其他分区的请求照常完成；通信恢复后立即校准 2 区"""
    loop.p.shift[1] = 6
    while not loop.events('doubt'):
        loop.run(1)
    loop.slaves.mute[2], loop.m.k['asked'] = loop.p.t + 240, 0b1100
    loop.run(1)
    loop.log.clear()
    loop.run(235)
    assert [z for _, z, _ in loop.events('check')] == [4, 3] or [z for _, z, _ in loop.events('check')] == [3, 4]
    assert sum(z == 2 for _, z in loop.goals()) == 0
    loop.run(15)
    assert loop.events('check')[-1][1] == 2 and off(loop, 2) < 1


def test_car_goes_home_after_restart(loop):
    """小车外出时控制器重启：原任务丢失，启动 30 min 后令小车返回充电点"""
    loop.m.k['asked'] = 0b1000
    loop.run(4)
    reboot(loop)
    loop.run(40)
    assert loop.goals()[-1][1] == 0 and loop.p.car.at(loop.p.t)[::2] == (0.0, 'dock')


def test_changed_sensor_same_as_python(monkeypatch):
    """突变后 1 h 起，偏差在 4 h 内缓慢增大 10 %RH，不触发突变报警：下一次现场测量时，Python 版与 C 版均以本次测量为准"""
    from sensors import Sensors
    was = Sensors.bias

    def bias(self, i):
        b, f = was(self, i), self.fault
        b[0, np.arange(len(f['jz'])), f['jz']] += 10 * np.clip((i - f['jt'] - 60) / 240, 0, 1)
        return b
    monkeypatch.setattr(Sensors, 'bias', bias)
    seen, learn = [], ccore.JointCar.learn

    def spy(self, k, z, m, model):
        seen.append((m[0] - self.b[0, k, z]) ** 2 / (self.C[0, 0, k, z] + self.R))
        learn(self, k, z, m, model)
    monkeypatch.setattr(ccore.JointCar, 'learn', spy)
    g = shadow([1, 2], days=4, skip=1)
    assert max(seen) > 25 and g['b'] < 2e-3 and g['bc'] < 0.05 and g['alarm'] == 0 and g['go'] <= 2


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
