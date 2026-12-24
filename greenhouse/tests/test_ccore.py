"""ESP32 用的 C 控制程序，在电脑上编译出来测。没有 C 编译器就跳过。运行：python -m pytest tests/test_ccore.py -q"""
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
    """改了 params.py 却忘了重新生成头文件，在这里会报出来"""
    assert export_c.OUT.read_text(encoding='utf-8') == export_c.text()


@pytest.mark.parametrize('kw', [dict(days=5, skip=1), dict(days=4, skip=1, summer=True)], ids=['冬天', '夏天'])
def test_same_as_python(kw):
    """从同样的状态出发，每一步的开度几乎一样；报警完全一样；派车最多差一两次一分钟"""
    g = shadow([1, 2], **kw)
    assert g['u'].max() < 1e-3 and g['b'] < 2e-3 and g['bc'] < 0.05
    assert g['alarm'] == 0 and g['go'] <= 2 and g['trips'] > 5


def test_c_controls_the_house():
    """由 C 版控制大棚，读数按寄存器取整，结果和 Python 版差不多"""
    a, b = run([3, 4], days=5, fix='joint'), run([3, 4], days=5, control=CControl, fix=CCar)
    assert np.abs(b['heat'] / a['heat'] - 1).max() < 0.01
    assert np.abs(b['over'] - a['over']).max() < 1 and np.abs(b['visits'] - a['visits']).max() < 0.7


# ---- 下面这些情况只有真的控制器才会遇到 ----
@pytest.fixture
def loop():
    q = Loop(Plant(8, days=4, faults=False))
    q.run(300)
    assert not q.events('doubt')
    return q


def test_unreadable_zone_keeps_its_devices(loop):
    """2 区断线 3 小时：它的设备保持原来的开度，其他区照常调；重新接上以后不误报警，照样控制"""
    before = loop.m.c['u'][0].copy()
    loop.slaves.mute[2] = 480
    loop.run(180)
    assert [(t, z) for t, z, _ in loop.events('lost')] == [(302, 2)]     # 连续 3 次读不到才算断线
    u = loop.m.c['u'][0]
    assert np.array_equal(u[1], before[1]) and np.abs(u[[0, 2, 3], HEAT] - before[[0, 2, 3], HEAT]).min() > 0.01
    rh = loop.run(240)
    assert [(t, z) for t, z, _ in loop.events('found')] == [(480, 2)]
    assert not loop.events('doubt') and np.abs(rh[-60:, 1] - 84).max() < 2


def test_saved_state_survives_power_loss(loop):
    """掉电 3 小时：设定值、读偏、模型系数都还在；把握变小了；重新开始以后不误报警"""
    m = loop.m
    m.c['plan'][0, 0], m.k['b'] = (0, 17, 82), [0.5, -0.5, 1, 0]
    m.c['manual'][0, 3, 6], m.c['until'][0, 3, 6] = 0, loop.p.t + 1000
    L.gh_plan_use(ptr(m.c), 0)
    s = np.zeros(1, CTRL_SAVED), np.zeros(1, CHECK_SAVED)
    L.gh_ctrl_save(ptr(m.c), ptr(s[0]))
    L.gh_check_save(ptr(m.k), ptr(s[1]))
    old = m.c.copy(), m.k.copy()
    for _ in range(180):                                                 # 控制器停了，设备保持原来的开度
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
    """Flash 里的数据坏了就不用，已有的状态一点不变"""
    for part, save, load, form in ((loop.m.c, L.gh_ctrl_save, L.gh_ctrl_load, CTRL_SAVED), (loop.m.k, L.gh_check_save, L.gh_check_load, CHECK_SAVED)):
        if bad[0] in form.names:
            s, before = np.zeros(1, form), part.tobytes()
            save(ptr(part), ptr(s))
            assert load(ptr(part.copy()), ptr(s))
            s[bad[0]] = bad[1]
            assert not load(ptr(part), ptr(s)) and before == part.tobytes()


def test_manual_and_back_without_a_jump(loop):
    """手动时听手动的，每一种设备都行；交还自动以后，加热从手动值慢慢变，不会突然跳"""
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
    """控制器漏了几分钟：按几分钟补算，不误报警，照样控制得住"""
    for _ in range(100):
        loop.run(1)
        loop.p.step(loop.slaves.u)
        loop.p.step(loop.slaves.u)
    assert not loop.events('doubt') and np.abs(loop.p.truth['RH'] - 84).max() < 2.5


def test_plan_follows_the_clock():
    """白天 18 ℃、夜里 14 ℃：到点就换，第一段之前用昨天最后一段的；湿度一直管得住"""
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
    """手动 30 分钟，到点交还自动；不限时的一直手动；这个区断着线也照样到点"""
    c, t = loop.m.c, loop.p.t
    c['manual'][0, :, 6], c['until'][0, 0, 6], c['until'][0, 1, 6] = 1, t + 30, t + 30
    loop.slaves.mute[2] = t + 60
    loop.run(30)
    assert loop.state()['zones'][0]['left'][6] == 1 and (loop.slaves.u[[0, 2, 3], 6] == 1).all()
    loop.run(1)
    s = loop.state()['zones']
    assert [z['manual'] for z in s] == [0, 0, 64, 64] and s[0]['left'][6] == 0 and loop.slaves.u[0, 6] == 0 and loop.slaves.u[2, 6] == 1


def test_timer_after_the_clock_went_back(loop):
    """时间往回走了：剩下的时间比一天还长，不能让设备一直手动下去"""
    c = loop.m.c
    c['manual'][0, 0, 0], c['until'][0, 0, 0] = 1, loop.p.t + 5000
    loop.run(1)
    assert c['manual'][0, 0, 0] == -1 and c['until'][0, 0, 0] == 0


def test_guard_overrules_the_hand(loop):
    """手动把加热开满、风机和侧窗关死：到 35 ℃ 保护动作，降到 33 ℃ 以下放手，不会一直热下去"""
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
    """2 区的传感器坏了，但设备还听使唤：先保持原样，半小时后跟着旁边的区走；这时手动照样管用"""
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
    """传感器坏了，读数超出量程：当作没读到，设备保持原样，不拿错的数去控制"""
    r = np.array([(16, 84, 800, 75)], SAMPLE['zone'].base)
    assert L.gh_sane(ptr(r))
    for k, v in bad.items():
        r[k] = v
    assert not L.gh_sane(ptr(r))


@pytest.mark.parametrize('t', [2000, 10])
def test_clock_jumps(loop, t):
    """时间突然往前跳一大截，或者倒退（换了一次仿真）：模型重新开始，不误报警，也不会算出不正常的数"""
    loop.p.t = t
    loop.run(200)
    k = loop.m.k[0]
    assert not loop.events('doubt') and np.isfinite(k['C']).all() and np.linalg.eigvalsh(k['C']).min() > -1e-6
    assert all(np.isfinite(loop.m.c[x]).all() for x in ('u', 'I', 'light'))


def test_learned_is_dropped_when_time_goes_back(loop):
    """时间往回走，说明仿真重新开始，换了一座大棚：学到的读偏作废，人改过的设定还在"""
    k, c = loop.m.k, loop.m.c
    k['b'][0], c['plan'][0, 0] = 3, (0, 16.1, 80)
    loop.run(1)
    assert np.abs(k['b'][0]).min() > 2
    loop.p.t = 10
    loop.run(1)
    assert (k['b'][0] == 0).all() and k['C'][0, :, 0, 0] == pytest.approx(4, abs=0.01) and c['RH_set'][0] == 80


def test_car_that_never_answers():
    """派出去的车一直没有结果：40 分钟后放弃，隔一刻钟再派，不会卡死；车不在线就不派"""
    q = Loop(Plant(8, days=4, faults=False))
    q.p.car.go = lambda *a: None
    q.run(400)
    trips = [t for t, z in q.goals() if z]
    assert len(trips) >= 5 and all(b - a >= 55 for a, b in zip(trips, trips[1:]))
    q.run(200, car=False)
    assert [t for t, z in q.goals() if z][-1] < 401 and len(q.events('late')) >= 4


def test_asked_zone_is_visited_first(loop):
    """有人要求去看 4 区：下一趟就去 4 区，看完就不再惦记"""
    loop.log.clear()
    loop.m.k['asked'] = 0b1000
    loop.run(15)
    assert loop.events('check')[0][1] == 4 and loop.m.k['asked'][0] == 0


# ---- Modbus 帧 ----
@pytest.mark.parametrize('body,crc', [('01030000000A', 'C5CD'), ('1103006B0003', '7687'), ('313233343536373839', '374B')])
def test_crc_known_values(body, crc):
    """和公开的例子对：前两个是 Modbus 说明里常用的请求，最后一个是 CRC-16/MODBUS 的标准检验值"""
    b = bytes.fromhex(body)
    assert L.mb_crc16(b, len(b)).to_bytes(2, 'little').hex().upper() == crc


def test_parse_refuses_wrong_answers():
    """回应太短、CRC 不对、地址或功能码不对、长度不对，都不能当成读到了数"""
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
