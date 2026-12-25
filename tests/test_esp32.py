"""固件集成测试：固件在 QEMU 中运行，控制仿真大棚，不依赖后端。仿真按分钟推进，速度远高于实时。

先编译固件（python firmware/esp.py build），再运行：python -m pytest tests/test_esp32.py -q
端口动态分配，可并行执行多组测试，例如分别指定 -k watchdog 和 -k update
"""
import http.server
import json
import queue
import re
import socket
import threading
import time
import numpy as np
import pytest
import esp
from params import DAY
from pc import Loop
from plant import Line, Mqtt, Plant, World
from test_server import Rig, until

DATE = 20811 * DAY                                                       # 2026 年 12 月 24 日 0 点
HANG = esp.WORK.parent / 'hang'                                          # 看门狗测试固件的编译目录，首次编译需数分钟


def free():
    """返回一个空闲端口"""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Quiet:
    """不连接 MQTT 时使用的空实现"""
    def __init__(self):
        self.inbox = queue.SimpleQueue()

    def send(self, *a):
        pass


class Bench:
    """测试台：一台 ESP32、被控对象、MQTT 服务器和一个监听客户端。heard 为 ESP32 发出的全部消息：[(主题, 内容)…]"""
    def __init__(self, folder, plant, rig=None, id='1', net=True, work=esp.WORK):
        self.rig, self.id, self.net, self.work, self.serial, self.heard = rig or Rig(folder, port=free(), keep=True), id, net, work, free(), []
        self.folder, self.late, self.name = folder, [], f'esp32-{id}'
        if net:
            if not rig:
                self.rig.broker()
                self.rig.c.connect('127.0.0.1', self.rig.port, 5)
                self.rig.c.loop_start()
            self.listen()
        self.world = World(plant, Line(f'127.0.0.1:{self.serial}'), Mqtt('127.0.0.1', self.rig.port, id) if net else Quiet(), 0)

    def listen(self):
        root = f'greenhouse/{self.id}/'
        c, old = self.rig.c, self.rig.c.on_connect
        c.message_callback_add(root + '#', lambda c, _, m: self.heard.append((m.topic.removeprefix(root), json.loads(m.payload))))
        topics = [(root + k, 1) for k in ('state', 'past', 'event', 'info', 'online/esp32')]
        c.on_connect = lambda c, *a: (old and old(c, *a), c.subscribe(topics))                             # 服务器重启后须重新订阅
        c.subscribe(topics)

    def power(self, **kw):
        """上电，不等待启动完成"""
        self.rig.start(self.name, esp.command(self.id, self.serial, self.rig.port, work=self.work, home=self.folder, **kw), self.serial)

    def on(self, **kw):
        """上电，并等待其写入首个分钟的开度，此前仿真时间不推进"""
        self.power(**kw)
        self.world.slaves.wrote.clear()
        self.world.slaves.asked = False
        self.wait(self.world.slaves.ready, 30, speed=0.2)                # 写入失败时，5 s 后进入下一分钟，由控制器重试
        if self.net and 'broker' in self.rig.jobs:
            self.wait(self.info, 20)
        return self

    def off(self):
        self.rig.kill(self.name)

    def wait(self, what, seconds=20, speed=0):
        """等待 what() 成立。等待期间被控对象继续响应总线，仿真时间按 speed 推进，默认暂停"""
        self.world.speed, self.world.since = speed, time.monotonic()
        try:
            return until(lambda: self.world.once() or what(), seconds)
        finally:
            self.world.speed = 0

    def run(self, minutes, each=lambda: None, speed=60):
        """运行 minutes 分钟，返回湿度真值 (minutes, 4)。late 记录控制器未及时响应的分钟；每分钟结束时调用 each；speed 为每秒最多推进的分钟数"""
        w, out, end = self.world, [], time.monotonic() + minutes
        w.speed, w.since = speed, time.monotonic()
        for _ in range(minutes):
            t, ready = w.plant.t, False
            while w.plant.t == t:
                ready = w.slaves.ready()
                w.once()
                assert time.monotonic() < end, '仿真过慢，平均每个仿真分钟耗时超过 1 s'
            self.late += [t] * (not ready)
            out.append(w.plant.truth['RH'])
            each()
        w.speed = 0
        return np.array(out)

    def of(self, topic):
        return [d for k, d in self.heard if k == topic]

    def info(self):
        return self.of('info')[-1] if self.of('info') and self.of('online/esp32')[-1:] == [1] else None

    def events(self, kind):
        return [d for d in self.of('event') if d['type'] == kind]

    def do(self, **command):
        """下发一条指令并等待响应"""
        command['id'] = id = 1 + len(self.events('reply'))
        self.rig.c.publish(f'greenhouse/{self.id}/command', json.dumps(command), 1)
        self.wait(lambda: any(d['id'] == id for d in self.events('reply')), 5)
        r = next(d for d in self.events('reply') if d['id'] == id)
        return r['ok'], r.get('why')

    def log(self):
        return re.sub(r'\x1b\[[0-9;]*m', '', (self.rig.folder / f'{self.name}.log').read_text(encoding='utf-8', errors='replace'))


@pytest.fixture
def bench(tmp_path, request):
    made = []

    def make(plant=None, **kw):
        made.append(Bench(tmp_path, plant or Plant(5, days=4, base=DATE), **kw))
        return made[-1]
    yield make
    made[0].rig.close()


def bias(state):
    return np.array([z['RH'] - z['RHfix'] for z in state['zones']])


def test_same_as_pc(bench):
    """离线运行 10 小时：QEMU 中的固件与电脑端控制器（同一份 C 代码）得到的湿度一致"""
    b, start = bench(net=False).on(), time.monotonic()
    a = b.run(600)
    print(f'600 个仿真分钟耗时 {time.monotonic() - start:.0f} 秒')
    p = Loop(Plant(5, days=4, base=DATE)).run(600, car=False)
    assert b.late == [] and p.std() > 0.5
    assert np.abs(a - p).max() < 0.05


def test_watchdog(bench):
    """控制任务每 90 分钟进入一次死循环（使用专门编译的固件）：看门狗 10 s 后复位，偏差估计保留，控制恢复"""
    esp.build(HANG, hang=90)
    b = bench(work=HANG).on()
    rh = b.run(300)
    b.wait(lambda: len(b.events('boot')) == 4 and b.info())
    assert [e['reason'] for e in b.events('boot')] == ['power'] + ['watchdog'] * 3 and b.info()['boot'] == 'watchdog'
    assert len(b.late) <= 24 and b.log().count('Guru Meditation') == 0   # 被控对象每分钟最多等待 3 s，因此每次复位会缺失数个仿真分钟
    s = {d['t'] - DATE: d for d in b.of('state') + b.of('past')}
    before, after = (max(t for t in s if t < 180), min(t for t in s if t >= 180))
    assert np.abs(bias(s[before]) - bias(s[after])).max() < 0.3 and np.abs(bias(s[after])).max() > 0.5
    assert np.abs(rh[-60:] - 84).max() < 2.5
    print('看门狗复位 3 次，共缺失', len(b.late), '个仿真分钟')


def test_nothing_is_lost(bench):
    """断网期间掉电一次：控制无缺失，4 区通信恢复后的待校准状态保留；网络恢复后先上报实时状态，再续传全部缺失的状态和事件"""
    b = bench(Plant(3, days=6, base=DATE)).on()
    b.run(90)
    b.wait(lambda: len(b.of('state')) == 91)
    b.rig.kill('broker')
    b.world.slaves.mute[4] = DATE + 125
    b.run(60)
    b.off()
    b.on()
    b.run(60)
    assert b.late == []
    n = len(b.heard)
    b.rig.broker()
    b.wait(lambda: len({d['t'] for d in b.of('state') + b.of('past')}) == 211, 40)
    new = [(k, d) for k, d in b.heard[n:] if k in ('state', 'past', 'event')]
    assert [d['t'] for k, d in new if k == 'state'][0] >= DATE + 209
    s = {d['t'] - DATE: d for d in b.of('state') + b.of('past')}
    assert sorted(s) == list(range(211))
    assert [[z['doubt'] for z in s[t]['zones']] for t in (124, 126, 149, 155)] == [[0] * 4] + [[0, 0, 0, 1]] * 3
    told = [(e['type'], e['t'] - DATE) for e in b.of('event') if e['type'] in ('lost', 'found', 'boot')]
    assert [k for k, _ in told] == ['boot', 'lost', 'found', 'boot'] and np.abs(np.array([t for _, t in told]) - [0, 92, 125, 150]).max() <= 1
    past = [d['t'] for d in b.of('past')]
    assert past == sorted(past) and len(b.of('state')) + len(past) <= 211 + 3                            # 允许少量重复


def test_commands(bench):
    """设定计划按时切换，定时手动到期恢复自动控制，掉电后均保留；分区无响应时拒绝手动控制；停机 3 min 以上时，各区均待校准；总线整体中断后，逐区上报通信恢复"""
    b = bench(Plant(5, days=4, base=DATE)).on()
    b.run(10)
    assert b.do(type='plan', plan=[[0, 9, 84]]) == (False, '温度设定须在 10～25 ℃ 之间')
    assert b.do(type='plan', plan=[[0, 14, 84], [30, 18, 80]]) == (True, None)
    assert b.do(type='device', zone=2, device='lamp', value=1, minutes=40) == (True, None)
    assert b.do(type='device', zone=3, device='fan', value=0.5) == (True, None)
    b.wait(lambda: b.of('state')[-1]['zones'][2]['manual'] == 2)         # 时间未推进，指令仍立即执行并上报
    s = b.of('state')[-1]
    assert s['set'] == dict(T=14, RH=84) and s['zones'][1]['u'][6] == 1 and s['zones'][2]['u'][1] == 0.5
    b.wait(lambda: (b.world.slaves.u[1, 6], b.world.slaves.u[2, 1]) == (1, 0.5))
    b.run(10)
    b.wait(lambda: b.of('state')[-1]['t'] == DATE + 20)
    s = b.of('state')[-1]
    assert s['set'] == dict(T=14, RH=84) and s['plan'] == [[0, 14, 84], [30, 18, 80]] and s['zones'][1]['manual'] == 64 and 28 <= s['zones'][1]['left'][6] <= 31
    b.off()
    b.on()
    b.run(15)
    b.wait(lambda: b.of('state')[-1]['t'] == DATE + 35)
    s = b.of('state')[-1]
    assert s['set'] == dict(T=18, RH=80) and s['zones'][1]['manual'] == 64 and s['zones'][2]['manual'] == 2 and s['zones'][2]['u'][1] == 0.5
    b.run(20)
    b.wait(lambda: b.of('state')[-1]['t'] == DATE + 55)
    s = b.of('state')[-1]
    assert [z['manual'] for z in s['zones']] == [0, 0, 2, 0] and [z['doubt'] for z in s['zones']] == [0] * 4 and b.world.slaves.u[1, 6] == 0
    b.world.slaves.mute[4] = b.world.plant.t + 2
    b.run(1)
    b.wait(lambda: b.of('state')[-1]['t'] == b.world.plant.t)
    assert b.do(type='device', zone=4, device='lamp', value=1) == (False, '该分区通信中断，设备无法控制')
    assert b.do(type='device', zone=1, device='lamp', value=1)[0] and b.do(type='device', zone=1, device='lamp', value=None)[0]
    b.run(2)
    b.off()
    for _ in range(6):
        b.world.tick()
    b.on()
    b.run(1)
    b.wait(lambda: b.of('state')[-1]['t'] == b.world.plant.t - 1)
    s = b.of('state')[-1]
    assert [z['doubt'] for z in s['zones']] == [1] * 4 and s['zones'][2]['manual'] == 2 and not b.events('found')
    for _ in range(6):                                                   # 控制器运行期间无法读取总线
        b.world.tick()
    b.run(1)
    b.wait(lambda: [e['zone'] for e in b.events('found')] == [1, 2, 3, 4])


def test_two_houses(bench):
    """两台 ESP32 连接同一服务器，各自独立控制所属大棚"""
    a = bench(Plant(5, days=4, base=DATE)).on()
    b = bench(Plant(6, days=4, base=DATE), rig=a.rig, id='east-2').on()
    assert b.do(type='plan', plan=[[0, 20, 70]])[0]
    a.run(40), b.run(40)
    a.wait(lambda: len(a.of('state')) == 41), b.wait(lambda: len(b.of('state')) == 41)
    assert a.of('state')[-1]['set'] == dict(T=16.1, RH=84) and b.of('state')[-1]['set'] == dict(T=20, RH=70)
    assert a.of('state')[-1]['out'] != b.of('state')[-1]['out']
    a.wait(lambda: a.events('check')), b.wait(lambda: b.events('check'))


# ---- 远程升级 ----
@pytest.fixture
def shop():
    """模拟后端的固件下载接口：files 为 {文件名: 内容}"""
    files = {}

    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            b = files.get(self.path.removeprefix('/firmware/'))
            self.send_response(200 if b else 404)
            self.send_header('Content-Length', str(len(b or b'')))
            self.end_headers()
            self.wfile.write(b or b'')

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Answer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    files['port'] = s.server_port
    yield files
    s.shutdown()


SLOW = 180                                                               # 模拟器写入 Flash 较慢，单次下载约需 30 s，本机负载较高时更长


def program(work=esp.WORK):
    return (work / 'build/greenhouse.bin').read_bytes()


def test_update_refused(bench, shop):
    """下载失败、版本不符、文件损坏、下载中断：上报原因，保持原版本，控制不中断"""
    b, new = bench().on(), esp.renumber(program(), '1.1.0')
    b.run(10)
    shop.update({'good.bin': new, 'broken.bin': new[:300000] + bytes([new[300000] ^ 1]) + new[300001:], 'short.bin': new[:200000]})
    for file, version, why in (('none.bin', '1.1.0', '下载失败'), ('good.bin', '1.2.0', '版本不符'), ('broken.bin', '1.1.0', '校验失败'),
                               ('short.bin', '1.1.0', '校验失败|下载中断')):
        n = len(b.events('update'))
        assert b.do(type='update', port=shop['port'], file=file, version=version) == (True, None)
        b.wait(lambda: len(b.events('update')) > n, SLOW)
        assert not b.events('update')[-1]['ok'] and re.search(why, b.events('update')[-1]['why']), (file, b.events('update')[-1])
    assert b.do(type='update', port=shop['port'], file='good.bin', version='1.0.2') == (False, '当前已是该版本')
    b.run(10)
    assert b.late == [] and len(b.events('boot')) == 1


def test_update(bench, shop):
    """升级成功：下载期间控制不中断，自动重启后设定值和偏差估计保留，稳定运行 1 分钟后确认有效；再次掉电重启后仍为新版本"""
    b, start = bench().on(), time.monotonic()
    b.run(90)
    shop['good.bin'] = esp.renumber(program(), '1.1.0')
    assert b.do(type='plan', plan=[[0, 17, 80]])[0]
    before = b.of('state')[-1]
    assert b.do(type='update', port=shop['port'], file='good.bin', version='1.1.0') == (True, None)
    b.run(5)
    assert b.late == []
    b.wait(lambda: b.info() and b.info()['version'] == '1.1.0', SLOW)
    print(f'下载、校验和重启共耗时 {time.monotonic() - start:.0f} 秒')
    assert b.info()['boot'] == 'update'
    b.run(5)
    b.wait(lambda: b.of('state')[-1]['t'] >= b.world.plant.t - 1)
    after = b.of('state')[-1]
    assert after['set'] == dict(T=17, RH=80) and np.abs(bias(before) - bias(after)).max() < 0.5
    assert b.do(type='update', port=shop['port'], file='good.bin', version='1.3.0')[0] is False           # 处于试运行阶段
    b.wait(lambda: b.events('update'), 80)
    assert b.events('update')[-1]['ok'] and b.events('update')[-1]['version'] == '1.1.0'
    b.off()
    b.on()
    assert b.info()['version'] == '1.1.0' and b.info()['boot'] == 'power'


def test_bad_update_rolls_back(bench, shop):
    """新固件在试运行期间进入死循环：自动回滚至原版本，上报原因，控制恢复"""
    esp.build(HANG, hang=90)
    b = bench(Plant(5, days=4, base=DATE)).on()
    b.run(80)
    shop['bad.bin'] = esp.renumber(program(HANG), '6.6.6')
    assert b.do(type='update', port=shop['port'], file='bad.bin', version='6.6.6')[0]
    b.wait(lambda: len(b.events('boot')) == 2, SLOW)
    assert b.events('boot')[-1]['reason'] == 'update'
    n = len(b.of('info'))
    b.wait(lambda: len(b.of('info')) > n and b.info() and b.info()['version'] == '1.0.2', 60, speed=10)      # 第 90 分钟进入死循环
    b.wait(lambda: b.events('update') and len(b.events('boot')) == 3)
    assert b.info()['boot'] == 'rollback' and b.events('boot')[-1]['reason'] == 'rollback'
    assert b.events('update')[-1]['ok'] is False and b.events('update')[-1]['why'] == '6.6.6 版运行异常，已回滚至 1.0.2 版'
    b.late = []
    b.run(30)
    assert b.late == []
