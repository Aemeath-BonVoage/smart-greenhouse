"""演示数据的检查：预设事件按预期发生，校正值优于传感器读数。运行：python -m pytest tests/test_story.py -q"""
import numpy as np
import pytest
import ccore
from params import *

try:
    ccore.lib()
except RuntimeError as e:
    pytest.skip(str(e), allow_module_level=True)
from pc import DRIFT, STORY, history
from plant import NEW, Plant, Slaves
from record import ACTS

DAY0 = 20811 * DAY                                                       # 2026 年 12 月 24 日 0 点


@pytest.fixture(scope='module')
def week():
    """演示所用的一周历史数据和当日全天，与 record.py 相同"""
    h = history(until=DAY - 1, today=DAY0, story=STORY + ACTS, drift=DRIFT)
    S, V, E = ([d for topic, d in h['said'] if topic == k] for k in ('state', 'truth', 'event'))
    return S, V, E


def test_corrected_values_are_better_than_readings(week):
    """第 2 天起，除突变后等待校准的时段外，各分区校正值的误差均明显小于读数误差，漂移到期后保持不变"""
    S, V, _ = week
    ok = np.array([[not s['zones'][z]['doubt'] and not s['zones'][z]['lost'] for z in range(Z)] for s in S])
    e = {k: np.array([[s['zones'][z][k] - v['zones'][z][k[:-3] if k.endswith('fix') else k] for z in range(Z)] for s, v in zip(S, V)]) for k in ('RH', 'RHfix', 'CO2', 'CO2fix')}
    for day in range(2, 8):
        for z in range(Z):
            some = ok[:, z] & (np.arange(len(S)) // DAY == day)
            raw, fix, co2 = (np.sqrt((e[k][some, z] ** 2).mean()) for k in ('RH', 'RHfix', 'CO2fix'))
            assert fix < 1.2 and co2 < 60 and (fix < 0.75 * raw or raw < 1.3), (day, z + 1, raw, fix, co2)
    p = Plant(7, days=30, faults=False, drift=DRIFT)
    late = [p.sensors.bias(d * DAY)[:, 0] for d in (9, 12, 29)]
    assert np.allclose(late[0], late[1]) and np.allclose(late[1], late[2]) and np.abs(late[2][0]).max() < 5


def test_only_jumped_sensors_exceed_the_limit(week):
    """仅偏差突变的分区超过 5 %RH 的报警阈值，更换并校准后恢复正常"""
    S, _, _ = week
    far = np.array([[abs(s['zones'][z]['RH'] - s['zones'][z]['RHfix']) > 5 and s['zones'][z]['sd'] < 2 for z in range(Z)] for s in S])
    for z, (a, b) in {3: (3 * DAY + 570, 5 * DAY + 600), 2: (7 * DAY + 540, 7 * DAY + 720)}.items():       # 突变时刻与更换时刻
        t = np.flatnonzero(far[:, z - 1])
        assert a < t[0] < a + 40 and b - 60 < t[-1] < b + 20, (z, t[0] - a, t[-1] - b)
    assert not far[:, [0, 3]].any()


def test_replacement_in_time(week):
    """更换传感器的过程：通信中断，恢复后立即派车，现场校准后偏差估计接近新传感器的实际偏差"""
    _, _, E = week
    for z, t in ((3, DAY0 - 2 * DAY + 600), (2, DAY0 + 720)):
        after = [(e['t'] - t, e['type'], e) for e in E if e.get('zone') == z and 0 <= e['t'] - t < 60]
        assert [k for _, k, _ in after] == ['lost', 'found', 'check'], after
        assert after[0][0] == 3 and after[1][0] == 5 and after[2][0] < 16 and abs(after[2][2]['after'] - NEW) < 1.5


def test_triggers():
    """重复触发突变时偏差不累加；更换传感器清除湿度的全部偏差，不影响 CO2 漂移和其他分区；不缩短已有的通信中断"""
    p = Plant(7, days=20, faults=False, drift=DRIFT)
    p.t += 5 * DAY
    s, before = Slaves(p), p.sensors.bias(p.i)[:, 0].copy()
    s.act('jump', 2, value=6)
    s.act('jump', 2, value=6)
    assert p.shift.tolist() == [0, 6, 0, 0] and not s.mute
    s.act('mute', 2, 60)
    s.act('swap', 2, 5)
    after = p.sensors.bias(p.i)[:, 0]
    assert after[0, 1] == 0 and p.shift.tolist() == [0, NEW, 0, 0] and s.mute == {2: p.t + 60}
    assert np.array_equal(after[1], before[1]) and np.array_equal(np.delete(after[0], 1), np.delete(before[0], 1))
    real = Plant(3, days=10)                                             # 正式试验所用的偏差参数同样适用
    z = int(real.sensors.fault['jz'][0])
    real.play('swap', z + 1)
    assert real.sensors.bias(9 * DAY)[0, 0, z] == 0 and np.abs(real.sensors.bias(9 * DAY)[0, 0]).max() > 0
