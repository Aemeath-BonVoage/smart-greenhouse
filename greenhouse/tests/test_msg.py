"""固件消息模块测试：JSON 生成、指令解析和小车测量结果解析，使用与固件相同的 C 代码"""
import ctypes as ct
import json
import random
import numpy as np
import pytest
import ccore
from ccore import EVENTS, MINUTE, RESULT, Ask, Say, ptr
from params import *
from plant import Plant

try:
    L = ccore.lib()
except RuntimeError as e:
    pytest.skip(str(e), allow_module_level=True)
from pc import Loop


@pytest.fixture(scope='module')
def warm():
    """已运行一天的被控对象和控制器"""
    q = Loop(Plant(8, days=3, faults=False))
    q.run(DAY)
    return q


@pytest.fixture
def box(warm):
    m = warm.m
    keep = m.c.copy(), m.f.copy(), m.s.copy()
    m.ask = Ask(version=b'1.0.0')
    yield m, Say()
    m.c[:], m.f[:], m.s[:] = keep


def do(m, say, **cmd):
    L.gh_do_command(say.f, None, json.dumps(cmd, ensure_ascii=False).encode(), ptr(m.c), ct.byref(m.ask))
    (topic, r), = say.take()
    assert topic == 'event' and r['type'] == 'reply' and r['t'] == int(m.c['t'][0])
    return r


def tell(m, say, topic=b'state', lost=0):
    now = np.zeros(1, MINUTE)
    L.gh_minute_of(ptr(now), ptr(m.c), ptr(m.f), ptr(m.s), lost)
    L.gh_tell_state(say.f, None, topic, ptr(now))
    return say.take()[0]


def test_state(box):
    """消息格式与 docs/protocol.md 一致，数值与控制器状态一致"""
    m, say = box
    m.c['manual'][0, 1, 2], m.c['until'][0, 1, 2], m.c['guard'][0, 2] = 0.5, DAY + 44, -1
    m.f['b'][0, 0], m.f['sd'][0, 3], m.f['doubt'] = 1.5, 5, 0b1000
    topic, d = tell(m, say, b'past', 0b0010)
    assert topic == 'past' and list(d) == ['t', 'set', 'plan', 'out', 'zones'] and d['t'] == DAY - 1
    assert d['set'] == {'T': 16.1, 'RH': 84} and d['plan'] == [[0, 16.1, 84]]
    assert len(d['zones']) == 4 and list(d['zones'][0]) == 'T RH CO2 soil RHfix CO2fix sd light doubt lost guard u manual left'.split()
    z = d['zones']
    assert [x['lost'] for x in z] == [0, 1, 0, 0] and [x['doubt'] for x in z] == [0, 0, 0, 1] and [x['manual'] for x in z] == [0, 4, 0, 0]
    assert [x['guard'] for x in z] == [0, 0, 1, 0] and z[1]['left'] == [0, 0, 45, 0, 0, 0, 0, 0] and z[0]['light'] == pytest.approx(m.c['light'][0, 0], abs=0.051)
    assert z[0]['RH'] - z[0]['RHfix'] == pytest.approx(1.5, abs=0.011) and z[3]['sd'] == 5
    np.testing.assert_allclose([x['u'] for x in z], m.c['u'][0], atol=6e-4)


def test_longest_state_fits(box):
    """各数值均取最大长度时，消息不被截断"""
    m, say = box
    m.s['t'], m.s['To'], m.s['zone'] = 4e9, -20.55, (-10.55, 100.55, 6553, 100.5)
    m.c['u'], m.f['b'], m.f['bc'], m.c['manual'], m.c['until'], m.c['light'] = 0.00012345, -11.11, -5555, 1, 4000001440, 12.3
    m.c['slots'], m.c['plan'] = 6, (1439, 16.25, 84.25)
    d = tell(m, say, lost=15)[1]
    assert d['zones'][3]['left'][7] == 1440 and 1200 < len(json.dumps(d, separators=(',', ':'))) < 1650


def test_events(box):
    """报警、校准、派车和通信中断分别生成一条消息"""
    say, t = box[1], 1439
    e = np.zeros(1, EVENTS)
    e['go'], e['checked'], e['late'] = -1, -1, -1
    L.gh_tell_events(say.f, None, t, ptr(e), 0, 0)
    assert say.take() == []
    e['doubt'], e['jump'][0, 2], e['go'], e['checked'], e['late'] = 0b0100, -4.25, 2, 0, 3
    e['rh'], e['co2'], e['before'], e['after'] = 1.234, -20.4, 0.5, 1.2
    L.gh_tell_events(say.f, None, t, ptr(e), 0b0001, 0b1000)
    out = say.take()
    assert out[0] == ('car/goal', dict(id=t, zone=3, t=t))
    got = [d for topic, d in out[1:]]
    assert all(d.pop('t') == t for d in got)
    assert sorted(got, key=str) == sorted([dict(type='found', zone=1), dict(type='doubt', zone=3, jump=pytest.approx(-4.25, abs=0.06)), dict(type='lost', zone=4),
                                           dict(type='check', zone=1, rh=1.23, co2=-20, before=0.5, after=1.2), dict(type='late', zone=4)], key=str)
    e['go'] = -2
    L.gh_tell_events(say.f, None, t, ptr(e), 0, 0)
    assert say.take()[0] == ('car/goal', dict(id=t, zone=0, t=t))


def test_boot():
    say = Say()
    L.gh_tell_boot(say.f, None, 77, b'watchdog')
    L.gh_tell_update(say.f, None, 78, b'1.1.0', None)
    L.gh_tell_update(say.f, None, 79, b'1.1.0', '固件下载中断'.encode())
    assert [d for _, d in say.take()] == [dict(t=77, type='boot', reason='watchdog'), dict(t=78, type='update', ok=True, version='1.1.0'),
                                          dict(t=79, type='update', ok=False, why='固件下载中断')]


def test_commands(box):
    m, say = box
    assert do(m, say, id=1, type='plan', plan=[[420, 18.5, 84], [1140, 14, 82.5]]) == dict(t=DAY - 1, type='reply', id=1, ok=True)
    assert m.c['slots'] == 2 and m.c['T_set'] == 14 and m.c['RH_set'] == 82.5 and tell(m, say)[1]['plan'] == [[420, 18.5, 84], [1140, 14, 82.5]]
    assert do(m, say, id=1, type='plan', plan=[[60 * k, 16, 84] for k in range(6)])['ok'] and m.c['slots'] == 6
    assert do(m, say, id=2, type='device', zone=3, device='lamp', value=1)['ok'] and m.c['manual'][0, 2, 6] == 1
    assert do(m, say, id=3, type='device', zone=3, device='lamp', value=None)['ok'] and m.c['manual'][0, 2, 6] == -1
    assert do(m, say, id=4, type='device', zone=1, device='fan', value=0.35)['ok'] and m.c['manual'][0, 0, 1] == pytest.approx(0.35) and m.c['until'][0, 0, 1] == 0
    assert do(m, say, id=4, type='device', zone=1, device='fan', value=1, minutes=30)['ok'] and m.c['until'][0, 0, 1] == DAY + 29
    assert do(m, say, id=4, type='device', zone=1, device='mist', value=1, minutes=30)['ok'] and do(m, say, id=4, type='device', zone=1, device='mist', value=None)['ok']
    assert m.c['until'][0, 0, 5] == 0 and m.c['manual'][0, 0, 5] == -1
    assert do(m, say, id=5, type='auto')['ok'] and (m.c['manual'] == -1).all() and (m.c['until'] == 0).all()
    assert do(m, say, id=6, type='car', zone=4)['ok'] and m.ask.zones == 0b1000
    u = dict(type='update', port=8080, file='1.1.0-0123456789abcdef.bin', version='1.1.0')
    assert do(m, say, id=7, **u)['ok'] and m.ask.update and (m.ask.port, m.ask.file, m.ask.to) == (8080, b'1.1.0-0123456789abcdef.bin', b'1.1.0')
    assert not do(m, say, id=8, **u)['ok']                               # 升级进行中


def test_manual_takes_effect_at_once(box):
    """手动开度无需等待下一次计算；无响应的分区和由安全保护接管的设备不受影响，恢复自动的设备保持当前开度"""
    m, say = box
    m.c['guard'][0, 0], m.c['u'][0, 0] = 1, [0, 1, 1, 0.3, 0, 0, 0, 0]    # 1 区过热：加热、风机、侧窗、补光由安全保护接管
    before = m.c['u'][0].copy()
    for z, d, v in ((1, 'fan', 0.2), (1, 'mist', 1), (2, 'fan', 0.7), (2, 'heat', None), (4, 'lamp', 1)):
        assert do(m, say, id=1, type='device', zone=z, device=d, value=v)['ok']
    L.gh_ctrl_manual(ptr(m.c), 0b0111)                                   # 4 区无响应
    before[0, 5], before[1, 1] = 1, 0.7
    assert m.c['u'][0] == pytest.approx(before) and tell(m, say)[1]['zones'][1]['u'][1] == 0.7


def test_which_commands_change_the_state(box):
    """仅设定计划和手动状态变更时要求立即上报；派车、升级和无效指令不要求"""
    m, say = box

    def changed(**cmd):
        return L.gh_do_command(say.f, None, json.dumps(dict(cmd, id=1)).encode(), ptr(m.c), ct.byref(m.ask))
    assert changed(type='plan', plan=[[0, 16, 84]]) and changed(type='device', zone=1, device='fan', value=1) and changed(type='auto')
    assert not changed(type='car', zone=1) and not changed(type='plan', plan=[]) and not changed(type='update', port=1, file='a', version='2')


def test_unreachable_zone(box):
    """从站无响应的分区无法执行手动控制，指令返回失败；恢复自动不受限制"""
    m, say = box
    m.ask.deaf = 0b0100
    assert do(m, say, id=1, type='device', zone=3, device='lamp', value=1) == dict(t=DAY - 1, type='reply', id=1, ok=False, why='该分区通信中断，设备无法控制')
    assert (m.c['manual'][0, 2] == -1).all()
    assert do(m, say, id=2, type='device', zone=3, device='lamp', value=None)['ok'] and do(m, say, id=3, type='device', zone=2, device='lamp', value=1)['ok']


@pytest.mark.parametrize('cmd', [
    dict(type='plan'), dict(type='plan', plan=[]), dict(type='plan', plan=[[0, 9, 84]]), dict(type='plan', plan=[[0, 16, 95]]), dict(type='plan', plan=[[0, 16]]),
    dict(type='plan', plan=[0, 16, 84]), dict(type='plan', plan=[[0, 16, 84, 1]]), dict(type='plan', plan=[[0.5, 16, 84]]), dict(type='plan', plan=[['0', 16, 84]]),
    dict(type='plan', plan=[[60 * k, 16, 84] for k in range(7)]), dict(type='plan', plan=[[600, 16, 84], [0, 16, 84]]), dict(type='plan', plan=[[-1, 16, 84]]),
    dict(type='device', zone=1, device='fan', value=1, minutes=0), dict(type='device', zone=1, device='fan', value=1, minutes=1441),
    dict(type='device', zone=1, device='fan', value=1, minutes='30'), dict(type='device', zone=1, device='fan', value=1, minutes=1.5),
    dict(type='update'), dict(type='update', port=8080, file='../x', version='2'), dict(type='update', port=0, file='x', version='2'),
    dict(type='update', port=8080, file='x', version='1.0.0'), dict(type='update', port=8080, file='x' * 64, version='2'),
    dict(type='device', zone=0, device='fan', value=1), dict(type='device', zone=5, device='fan', value=1), dict(type='device', zone=1, device='rocket', value=1),
    dict(type='device', zone=1, device='fan', value=1.2), dict(type='device', zone=1, device='fan', value=-1), dict(type='device', zone=1, device='fan'),
    dict(type='device', zone=1, device='fan', value='on'), dict(type='device', zone=1.5, device='fan', value=1), dict(type='car'), dict(type='car', zone=9),
    dict(type='nonsense'), dict(), dict(inner=dict(type='auto', zone=1)), dict(why='"type":"auto"')])
def test_bad_commands_change_nothing(box, cmd):
    """无效指令：返回失败原因，控制器状态不变"""
    m, say = box
    before = m.c.tobytes()
    r = do(m, say, id=9, **cmd)
    assert not r['ok'] and len(r['why']) > 3 and before == m.c.tobytes() and not m.ask.zones and not m.ask.update


def test_car_result():
    good = {'id': 12, 'zone': 3, 'from': 17288, 'to': 17290, 'T': 16.2, 'RH': 84.4, 'CO2': 771}
    r = np.zeros(1, RESULT)

    def read(d):
        return L.gh_read_result((d if isinstance(d, str) else json.dumps(d)).encode(), ptr(r))
    assert read(good) and r[0].tolist() == (12, 2, 17288, 17290, pytest.approx(84.4), 771)
    assert read(' { "CO2" : 7.7e2 , "RH":84.4,"to":3,"from":1,"zone":1,"id":0,"x":{"id":[5]}}\n') and r['CO2'] == 770 and r['id'] == 0
    for k in ('id', 'zone', 'from', 'to', 'RH', 'CO2'):
        assert not read({a: b for a, b in good.items() if a != k}), k
    for bad in (dict(zone=0), dict(zone=5), dict(to=1), dict(RH=-3), dict(RH=400), dict(CO2=1e9), dict(RH=float('nan')), dict(id=-1), dict(id='12')):
        assert not read(dict(good, **bad)), bad


def test_garbage_does_no_harm(box):
    """模糊测试：随机改动有效指令中的若干字节，共输入 2 万次，程序不崩溃，设定值始终在允许范围内"""
    m, say = box
    g, r = random.Random(0), np.zeros(1, RESULT)
    seeds = [b'{"id":1,"type":"plan","plan":[[0,18,80],[600,14.5,84]]}', b'{"id":4,"type":"update","port":8080,"file":"a-1.bin","version":"2.0"}', b'{"id":2,"type":"device","zone":1,"device":"fan","value":0.5}', b'{"id":3,"type":"car","zone":2}',
             b'{"id":12,"zone":3,"from":17288,"to":17290,"T":16.2,"RH":84.4,"CO2":771}']
    for _ in range(20000):
        s = bytearray(g.choice(seeds))
        for _ in range(g.randint(1, 6)):
            k = g.randrange(len(s))
            s[k:k + g.randint(0, 2)] = bytes(g.choice(b'{}[]",:\\-+.0123456789eEnulT\x01\xff') for _ in range(g.randint(0, 2)))
        s = bytes(s).replace(b'\0', b'')
        L.gh_do_command(say.f, None, s, ptr(m.c), ct.byref(m.ask))
        L.gh_read_result(s, ptr(r))
    say.take()
    n = m.c['slots'][0]
    assert L.gh_plan_wrong(ptr(m.c['plan'].copy()), int(n)) is None and m.c['manual'].max() <= 1 and m.ask.zones < 16
    assert (m.c['until'] <= DAY - 1 + DAY).all() and len(m.ask.file) < 64 and len(m.ask.to) < 32
