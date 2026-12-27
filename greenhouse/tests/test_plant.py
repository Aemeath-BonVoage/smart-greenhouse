"""大棚与巡检小车仿真程序的测试，控制器一侧使用 C 语言的 Modbus 代码。运行：python -m pytest tests/test_plant.py -q"""
import json
import queue
import socket
import threading
import time
from types import SimpleNamespace
import numpy as np
import pytest
import ccore
from ccore import CCar, CControl
from params import *
from plant import Cart, Line, Plant, Slaves, World, crc16, warm, METERS
from sim import run

try:
    ccore.lib()
except RuntimeError as e:
    pytest.skip(str(e), allow_module_level=True)
from pc import Loop, Master


def test_same_as_simulation():
    """种子相同且均由 C 版控制器控制时，经 Modbus 逐分钟推进的结果与 sim.run 一致。
    仅比较前 2.5 天：小车的测量结果只有两位小数，此后有一次派车提前 1 min，两者逐渐出现差异"""
    loop, n = Loop(Plant(100, days=4)), DAY * 5 // 2
    a = loop.run(n)
    b = run([100], days=4, control=CControl, fix=CCar, keep=True)['log']['RH'][:n, 0]
    assert len(loop.events('check')) > 8 and b.std() > 0.5
    assert np.abs(a - b).max() < 0.05


def test_date_changes_nothing():
    """起始日期不影响仿真结果，仅使时间整体平移"""
    a, b = Loop(Plant(3, days=3)), Loop(Plant(3, days=3, base=20811 * DAY))
    assert np.array_equal(a.run(900), b.run(900)) and [(t + 20811 * DAY, z) for t, z in a.goals()] == b.goals()
    assert b.state()['t'] == 20811 * DAY + 899


def test_warm_start():
    """ESP32 接管前预先运行至第 2 天 8 时：时间正确，温湿度已处于受控状态"""
    p = Plant(1, days=3, base=20000 * DAY)
    warm(p, DAY + 480)
    assert p.t == 20001 * DAY + 480 and np.abs(p.read['RH'] - 84).max() < 2 and np.abs(p.truth['T'] - 16.1).max() < 1


# ---- Modbus ----
@pytest.fixture
def bus():
    p = Plant(1, days=3)
    s = Slaves(p)
    return p, s, Master(s.feed)


def test_registers(bus):
    """读数、气象站和开度均可正确读取，写入的开度可以读回"""
    p, s, m = bus
    p.t, p.out['T'] = 70000, -3.21
    for z in range(1, 5):
        code, v = m.read(z, 4)
        assert code == 0
        np.testing.assert_allclose(np.array(v) / [100, 100, 10, 100], [p.read[k][z - 1] for k in ('T', 'RH', 'CO2', 'soil')], atol=0.051)
    code, v = m.read(5, 5)
    assert code == 0 and v[0] == 65536 - 321 and v[3] << 16 | v[4] == 70000
    assert not s.ready()
    for z in range(1, 5):
        assert m.write(z, [z * 1000 + j for j in range(8)]) == 0
    assert s.ready() and m.read(3, 8, 3)[1] == [3000 + j for j in range(8)] and s.u[1, 7] == 0.2007
    assert m.write(2, [5000], reg=6) == 0 and s.u[1, 6] == 0.5           # 仅写入一个寄存器


def test_refuses_bad_requests(bus):
    """异常码：1 非法功能，2 非法数据地址，3 非法数据值。被拒绝的写入不改变任何状态"""
    p, s, m = bus
    assert m.read(5, 1, 3)[0] == 1 and m.write(5, [1]) == 1
    assert m.read(1, 5)[0] == 2 and m.read(1, 1, reg=4)[0] == 2 and m.write(1, [0] * 8, reg=1) == 2
    assert m.write(1, [10001]) == 3 and s.u.sum() == 0 and not s.wrote
    assert m.read(9, 1)[0] < 0                                           # 9 号从站不存在，无响应


def test_broken_bytes(bus):
    """逐字节到达、前有干扰字节、报文中有一位出错，均不影响后续请求；一次收到多个请求时，仅响应最后一个"""
    p, s, m = bus
    ask = bytes([1, 4, 0, 0, 0, 4])
    ask += crc16(ask)
    whole = s.feed(ask)
    assert whole and b''.join(s.feed(ask[i:i + 1]) for i in range(8)) == whole
    assert s.feed(b'\x00\xff\x13' + ask) == whole
    assert s.feed(ask[:3] + b'\x01' + ask[4:]) == b'' and whole in s.feed(ask)
    first = bytes([5, 4, 0, 0, 0, 5])
    assert s.feed((first + crc16(first)) * 3 + ask) == whole


def test_mute_zone(bus):
    """模拟 2 区通信中断：从站不响应，主循环也不等待其写回；到期后自动恢复"""
    p, s, m = bus
    s.mute[2] = 30
    assert m.read(2, 4)[0] < 0
    for z in (1, 3, 4):
        m.write(z, [0] * 8)
    assert s.ready()
    p.t = 30
    assert m.read(2, 4)[0] == 0


# ---- 巡检小车 ----
def test_car_moves_smoothly():
    """位置连续且不超过设定车速，最后 3 min 停在测点；按时返回测量结果；无任务时返回充电点"""
    own, jitter, truth = np.array([0.3, -20.0]), np.zeros((100, 2, 4)), np.array([[16.0] * 4, [80, 81, 82, 83], [700, 710, 720, 730]])
    for seed in range(20):
        c, got = Cart(own, jitter, seed), {}
        c.go(5, 4, 77)
        for t in range(5, 40):
            r = c.minute(t, truth)
            if r:
                got[t] = r
                c.go(t, 0)
            now = [c.at(t + f) for f in np.arange(0, 1, 0.02)]
            x = np.array([n[0] for n in now])
            assert np.abs(np.diff(x)).max() <= METERS * 0.02 + 1e-9
        done = 5 + 3 + EXTRA_MIN + STOP_MIN
        assert list(got) == [done] and got[done]['id'] == 77 and got[done]['from'] == done - 2
        assert got[done]['RH'] == pytest.approx(83.3) and got[done]['CO2'] == pytest.approx(710)
        c.go(50, 4, 78)
        assert c.at(done - 5 + 50 - 0.01)[2] == 'measure' and c.at(done - 5 + 50 - STOP_MIN + 0.01)[::2] == (42.0, 'measure')
    assert Cart(own, jitter).at(0) == (0.0, 0.0, 'dock')


def test_car_turns_around():
    """返回充电点途中收到新任务时，由当前位置折返"""
    c = Cart(np.zeros(2), np.zeros((9, 2, 4)))
    c.go(0, 4, 1)
    c.legs, c.end = [], (42.0, 'idle')
    c.go(20, 0)
    x = c.at(21)[0]
    c.go(21, 4, 2)
    assert 0 < x < 42 and c.at(21)[0] == pytest.approx(x) and c.at(21.01)[1] > 0


# ---- 扰动注入 ----
def test_door_and_splash_change_humidity():
    """冬季开门使湿度下降，洒水使湿度上升，且仅影响对应分区"""
    def after(kind):
        p = Plant(1, days=3, faults=False)
        if kind:
            p.play(kind, 3, 30)
        u = np.zeros((4, 8))
        u[:, :2] = 0.5                                                   # 加热和风机开度均为 50 %，湿度不会达到 100 %
        for _ in range(30):
            p.step(u)
        return p.truth['RH']
    base, door, splash = after(None), after('door'), after('splash')
    assert door[2] < base[2] - 3 and splash[2] > base[2] + 1 and abs(door[0] - base[0]) < 0.5


def test_jump_is_caught():
    """湿度传感器偏差突变 6 %RH：15 min 内报警，小车前往校准，估计误差降至 1.5 %RH 以内"""
    loop = Loop(Plant(5, days=3, faults=False))
    loop.run(DAY)
    loop.log.clear()
    loop.p.play('jump', 2, value=6)
    loop.run(30)
    (t, zone, d), = loop.events('doubt')
    assert zone == 2 and t < DAY + 15 and d['jump'] > 2.5 and loop.events('check')[0][1] == 2
    assert abs(loop.m.k['b'][0, 1] - 6) < 1.5


# ---- 完整程序：经 TCP 通信，仿真主循环与控制器在不同线程中运行 ----
class FakeBus:
    """代替 MQTT 连接，记录发出的消息"""
    def __init__(self):
        self.inbox, self.out = queue.SimpleQueue(), []

    def send(self, topic, data, qos=1):
        self.out.append((topic, json.loads(json.dumps(data))))


def test_time_waits_for_controller(monkeypatch):
    """收到控制器的首个请求前，时间不推进；此后未写入开度时，每分钟最多等待 3 s，避免首次写入失败时双方互相等待"""
    now = [100.0]
    monkeypatch.setattr('plant.time.monotonic', lambda: now[0])
    w = World(Plant(2, days=3), SimpleNamespace(swap=lambda *_: None), FakeBus())
    start = w.plant.t

    def wait(seconds):
        for _ in range(seconds):
            now[0] += 1
            w.once()
        return w.plant.t - start
    assert wait(20) == 0
    ask = bytes([5, 4, 0, 0, 0, 5])
    w.slaves.feed(ask + crc16(ask))
    assert [wait(2), wait(1), wait(18)] == [0, 1, 7]
    w.slaves.wrote.update(range(1, Z + 1))
    assert wait(1) == 8


def test_whole_program():
    """以 TCP 端口模拟 QEMU 的串口：读写正确，控制器写回后才推进下一分钟；格式错误的消息不影响运行；断开后可重新连接"""
    server = socket.create_server(('127.0.0.1', 0))
    bus, stop = FakeBus(), threading.Event()
    w = World(Plant(2, days=3), Line(f'127.0.0.1:{server.getsockname()[1]}'), bus, speed=60)
    th = threading.Thread(target=lambda: [w.once() for _ in iter(stop.is_set, True)], daemon=True)
    th.start()
    try:
        for lap in range(2):                                             # 第二轮：断开后重新连接
            s, _ = server.accept()
            s.settimeout(1)

            def ask(b):
                s.sendall(b)
                n = 13 if b[1] == 4 and b[0] < 5 else 15 if b[1] == 4 else 8
                r = b''
                while len(r) < n:
                    r += s.recv(64)
                return r
            m = Master(ask)
            for raw in ('不是 JSON', '[]', '{"type":"door","zone":9}', '{"type":"jump","zone":1}'):
                bus.inbox.put(('sim', raw.encode()))
            seen = []
            while len(set(seen)) < 20:
                seen.append(m.minute())
            new = sorted(set(seen))
            assert new == list(range(new[0], new[0] + 20))               # 逐分钟推进，无跳跃
            bus.inbox.put(('car/goal', json.dumps(dict(id=lap, zone=2, t=new[-1])).encode()))
            until = time.time() + 5
            while not any(k == 'car/result' and d['id'] == lap for k, d in bus.out) and time.time() < until:
                m.minute()
            assert any(k == 'car/result' and d['id'] == lap and d['zone'] == 2 for k, d in bus.out)
            s.close()
        kinds = {k for k, _ in bus.out}
        assert kinds == {'truth', 'car/state', 'car/result'} and th.is_alive()
    finally:
        stop.set()
        th.join(5)
        server.close()
