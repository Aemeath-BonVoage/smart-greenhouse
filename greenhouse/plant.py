"""大棚和小车的仿真程序：在 Modbus 总线上扮演全部从站，在 MQTT 上扮演小车。接口见 docs/protocol.md。

    python plant.py                       每秒走一个仿真分钟
    python plant.py --speed 0.5 --seed 7  慢一半，换一组天气和故障
    python plant.py --help                全部选项

每一分钟都等控制器把开度写回来才往前走，所以同一个种子每次结果一样。控制器停了也不会一直等，等满 WAIT 秒就按原来的开度继续。
"""
import argparse
import json
import os
import pickle
import queue
import socket
import time
from datetime import date
import numpy as np
from params import *
from controller import Controller
from house import House, hs, ppm
from sensors import Sensors
from sim import draw

WAIT = 3.0                                                               # 最多等控制器多少秒
METERS = CAR_SPEED * 60                                                  # 小车一分钟走多远 m


class Cart:
    """自主巡检小车：在地面的过道上来回走，没有导轨。开到测点停 3 分钟，测这个区的湿度和 CO2。

    走法和 car.py 一样，只是位置连续，网页靠它画动画。路上有人挡着就停下来等，用的是每趟多留的那 1 分钟。
    """
    def __init__(self, own, jitter, seed=0, base=0):
        self.own, self.jitter, self.rng, self.base = own, jitter, np.random.default_rng(seed), base
        self.legs, self.job, self.past = [], None, []                    # 行程、正在做的任务、最近 3 分钟各区的真值
        self.end = 0.0, 'dock'                                           # 行程走完以后停在哪里，在干什么

    def at(self, t):
        """t 时刻（仿真分钟，可以是小数）的位置 m、速度 m/s、状态"""
        for a, b, x0, x1, what in self.legs:
            if t < b:
                return x0 + (x1 - x0) * max(0.0, t - a) / (b - a), (x1 - x0) / (b - a) / 60, what
        return self.end[0], 0.0, self.end[1]

    def go(self, t, zone, id=0):
        """t 时刻出发去 zone 区（1～4），0 表示回充电点"""
        x, self.legs = self.at(t)[0], []
        to = ZONE_X[zone - 1] if zone else 0.0
        drive, what = abs(to - x) / METERS, 'drive' if zone else 'back'

        def leg(b, x1, what):
            a, x0 = (self.legs[-1][1], self.legs[-1][3]) if self.legs else (t, x)
            if b > a:
                self.legs.append((a, b, x0, x1, what))
        stop, late = self.rng.uniform(0.2, 0.8), self.rng.uniform(0.2, 0.7) * (self.rng.uniform() < 0.3) * (drive > 0.3)
        leg(t + stop * drive, x + stop * (to - x), what)
        leg(t + stop * drive + late, x + stop * (to - x), 'wait')        # 路上有人，等他走开
        leg(t + drive + late, to, what)
        self.job, self.end = None, (0.0, 'dock')
        if zone:
            done = t + max(1, int(np.ceil(drive))) + EXTRA_MIN + STOP_MIN
            leg(done - STOP_MIN, to, 'align')                            # 对准测点
            leg(done, to, 'measure')
            self.job, self.end = dict(id=id, zone=zone, done=done), (to, 'idle')

    def minute(self, t, truth):
        """大棚走到了 t：记下真值；刚好测完就返回结果，否则返回 None"""
        self.past = (self.past + [truth])[-STOP_MIN:]
        if not self.job or t < self.job['done']:
            return None
        z, job, self.job = self.job['zone'] - 1, self.job, None
        T, rh, co2 = np.mean(self.past, 0)[:, z]
        rh, co2 = (rh, co2) + self.own + self.jitter[(t - self.base) % len(self.jitter)][:, z]
        return {'id': job['id'], 'zone': job['zone'], 'from': t - STOP_MIN + 1, 'to': t, 'T': T, 'RH': rh, 'CO2': co2}


class Plant:
    """一座大棚、四套固定传感器和一辆小车，一分钟一步。同一个种子、同样的开度，和 sim.run 算出来的一样。

    控制器只看得到 read（读数）和小车的结果。truth（真值）只用来画对比图。base 是从哪一天的 0 点开始，时间 t 从它算起。
    """
    def __init__(self, seed=1, days=60, summer=False, wide=1.0, day_err=0.0, faults=True, base=0):
        d = draw([seed], days, summer=summer, wide=wide)
        self.n, self.t, self.base, self.To, self.Ho, self.G = days * DAY, base, base, d['To'], d['Ho'], d['G']
        self.house, self.sensors = House((1, Z), **d['house'], summer=summer, day_err=day_err), Sensors(d['noise'], d['fault'] if faults else None)
        self.car, self.shift = Cart(d['own'][0], d['jitter'][:, :, 0], seed, base), np.zeros(Z)
        self.events = []                                                 # 开门、洒水：（哪一种，几区，从什么时候，到什么时候）
        if faults:
            for kind, long in (('door', 60), ('splash', 20)):
                z, t = d[kind]
                self.events.append((kind, int(z[0]) + 1, base + int(t[0]), base + int(t[0]) + long))
        self.look()

    @property
    def i(self):
        """从开始到现在走了几分钟，天气和故障都按它取"""
        return self.t - self.base

    def look(self):
        """记下现在的读数和真值，返回小车的结果（没有就是 None）"""
        i, s = self.i % self.n, self.sensors.read(self.i, self.house)
        self.read = dict(T=s['yT'][0], RH=s['y'][0] + self.shift, CO2=s['yC'][0], soil=s['soil'][0])
        self.truth = dict(T=self.house.T[0], RH=s['rh'][0], CO2=s['C'][0], soil=100 * self.house.W[0] / SOIL)
        self.out = dict(T=self.To[i, 0], RH=100 * self.Ho[i, 0] / hs(self.To[i, 0]), G=self.G[i, 0])
        return self.car.minute(self.t, np.stack([self.truth[k] for k in ('T', 'RH', 'CO2')]))

    def told(self):
        """这一分钟的 truth"""
        return dict(t=self.t, zones=[tidy({k: v[z] for k, v in self.truth.items()}) for z in range(Z)])

    def step(self, u):
        """设备按 u（4 个区 × 8 种，0～1）开一分钟，时间加 1，返回小车的结果"""
        i, extra = self.i % self.n, dict(door=np.zeros((1, Z)), splash=np.zeros((1, Z)))
        for kind, z, a, b in self.events:
            if a <= self.t < b:
                extra[kind][0, z - 1] = dict(door=4e-3, splash=2.5e-5)[kind]
        self.house.advance({d: np.asarray(u, float)[None, :, j] for j, d in enumerate(DEV)},
                           self.G[i, 0], self.To[i, 0], self.Ho[i, 0], extra['door'], extra['splash'])
        self.t += 1
        return self.look()

    def play(self, kind, zone, minutes=0, value=0):
        """演示用：有人开门 door、洒水 splash，湿度传感器突然读偏 jump"""
        if kind == 'jump':
            self.shift[zone - 1] += value
        else:
            self.events = [e for e in self.events if e[3] > self.t] + [(kind, zone, self.t, self.t + minutes)]


def today():
    """今天 0 点是 1970 年以来的第几分钟"""
    return (date.today() - date(1970, 1, 1)).days * DAY


def warm(plant, until):
    """ESP32 接手之前，先由 Python 版控制器照看 until 分钟，这样演示不用从第一天半夜看起"""
    c = Controller((1, Z))
    while plant.i < until:
        i, r = plant.i % plant.n, plant.read
        u = c.step(plant.i, *(r[k][None] for k in ('T', 'RH', 'CO2', 'soil')), plant.G[i][:, None], plant.To[i][:, None], plant.Ho[i][:, None])
        plant.step(np.stack([u[d][0] for d in DEV], 1))


# ---- Modbus-RTU 从站 ----
def crc16(b):
    c = 0xFFFF
    for x in b:
        c ^= x
        for _ in range(8):
            c = c >> 1 ^ 0xA001 if c & 1 else c >> 1
    return c.to_bytes(2, 'little')


def words(*v):
    """一串数变成寄存器的字节，高字节在前。超出范围的取边上的值，负数用补码"""
    return b''.join((int(np.clip(np.round(x), -32768 if signed else 0, 32767 if signed else 65535)) & 0xFFFF).to_bytes(2, 'big')
                    for x, signed in ((x, False) if np.isscalar(x) else (x[0], True) for x in v))


class Slaves:
    """从站 1～4 是四个区，5 是室外气象站。feed 收字节，返回要回的字节。

    串口没有“一条消息”的边界：不完整就先存着；CRC 不对就往后挪一个字节重新找，不回应，和真设备一样。
    """
    def __init__(self, plant):
        self.plant, self.buf, self.u = plant, b'', np.zeros((Z, 8))
        self.wrote, self.mute = set(), {}                                # 这一分钟哪些区写过开度；哪些从站装作断线，到什么时候

    def silent(self, a):
        return self.mute.get(a, 0) > self.plant.t

    def ready(self):
        """能回应的区是不是都写过开度了"""
        return all(z in self.wrote or self.silent(z) for z in range(1, Z + 1))

    def feed(self, data):
        self.buf, out = self.buf + data, b''
        while len(self.buf) >= 8:
            n = 9 + self.buf[6] if self.buf[1] == 0x10 else 8
            if len(self.buf) < n:
                break
            f = self.buf[:n]
            if crc16(f[:-2]) != f[-2:]:
                self.buf = self.buf[1:]
                continue
            self.buf = self.buf[n:]
            if 1 <= f[0] <= Z + 1 and not self.silent(f[0]):
                r = f[:1] + self.answer(f[0], f[1], f[2] << 8 | f[3], f[4] << 8 | f[5], f[6:-2])
                out += r + crc16(r)
        return out

    def inputs(self, a):
        p, o = self.plant, self.plant.out
        if a > Z:
            return words((o['T'] * 100,), o['RH'] * 100, o['G'] * 10, p.t >> 16, p.t & 0xFFFF)
        r = {k: v[a - 1] for k, v in p.read.items()}
        return words((r['T'] * 100,), min(r['RH'], 100) * 100, r['CO2'] * 10, r['soil'] * 100)

    def answer(self, a, fc, reg, n, body):
        def refuse(code):                                                # 01 功能码不支持，02 地址不对，03 数值不对
            return bytes([fc | 0x80, code])
        if fc == 0x04:
            have = self.inputs(a)
        elif fc in (0x03, 0x10) and a <= Z:
            have = words(*self.u[a - 1] * 10000)
        else:
            return refuse(1)
        if reg + n > len(have) // 2:
            return refuse(2)
        if n < 1:
            return refuse(3)
        if fc != 0x10:
            return bytes([fc, 2 * n]) + have[2 * reg:2 * (reg + n)]
        v = [body[i] << 8 | body[i + 1] for i in range(1, len(body) - 1, 2)]
        if body[0] != 2 * n or len(v) != n or max(v) > 10000:
            return refuse(3)
        self.u[a - 1, reg:reg + n] = np.array(v) / 10000
        self.wrote.add(a)
        return bytes([fc, reg >> 8, reg & 0xFF, n >> 8, n & 0xFF])


# ---- 连起来 ----
class Line:
    """QEMU 把 ESP32 的串口 1 接到本机的 TCP 端口，这里连上去。断了就隔一秒重连"""
    def __init__(self, host, port):
        self.at, self.s, self.next = (host, port), None, 0.0

    def swap(self, slaves, wait):
        """等最多 wait 秒：收到请求就让从站回应"""
        if not self.s:
            if time.monotonic() < self.next:
                return time.sleep(min(wait, 0.05))
            try:
                self.s = socket.create_connection(self.at, 0.5)
                self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                print('串口接上了', flush=True)
            except OSError:
                self.next = time.monotonic() + 1
                return
        try:
            self.s.settimeout(max(wait, 1e-3))
            data = self.s.recv(4096)
            if not data:
                raise ConnectionError
            self.s.sendall(slaves.feed(data))
        except TimeoutError:
            if wait >= 0.02:
                slaves.buf = b''                                         # 总线静了这么久，剩下的半截不会再来了
        except OSError:
            print('串口断了', flush=True)
            self.s.close()
            self.s, slaves.buf, self.next = None, b'', time.monotonic() + 1


class Mqtt:
    """大棚和小车各连一次 MQTT 服务器：它们本来是两台设备，谁掉线了要分得清。收到的消息放进 inbox，由主循环处理"""
    def __init__(self, host, port, id='1'):
        self.inbox, self.root = queue.SimpleQueue(), f'greenhouse/{id}/'
        self.sim, self.car = self.join(host, port, id, 'sim', 'sim'), self.join(host, port, id, 'car', 'car/goal')

    def join(self, host, port, id, who, topic):
        import paho.mqtt.client as mqtt
        c, online = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f'{who}-{id}'), f'{self.root}online/{who}'
        if os.getenv('GH_MQTT_USER'):
            c.username_pw_set(os.environ['GH_MQTT_USER'], os.getenv('GH_MQTT_PASSWORD'))
        c.will_set(online, '0', 1, True)
        c.on_connect = lambda c, *a: (c.subscribe(self.root + topic, 1), c.publish(online, '1', 1, True))
        c.on_message = lambda c, _, m: self.inbox.put((m.topic.removeprefix(self.root), m.payload))
        c.max_inflight_messages_set(500)
        c.connect_async(host, port, 15)
        c.loop_start()
        return c

    def send(self, topic, data, qos=1):
        who = self.car if topic.startswith('car/') else self.sim
        who.publish(self.root + topic, json.dumps(data, ensure_ascii=False, separators=(',', ':')), qos)


    def replay(self, said):
        """把以前的消息一口气发出去，等服务器都收下了才返回"""
        for topic, data in said:
            last = self.sim.publish(self.root + topic, json.dumps(data, ensure_ascii=False, separators=(',', ':')), 1)
        last.wait_for_publish(60)


def tidy(d):
    """数字留两位小数，数组变成列表"""
    return {k: v if isinstance(v, (int, str)) else round(float(v), 2) for k, v in d.items()}


class World:
    """主循环：大棚、串口、MQTT。speed 是一秒走几个仿真分钟，0 是暂停"""
    def __init__(self, plant, line, bus, speed=1.0):
        self.plant, self.line, self.bus, self.speed = plant, line, bus, speed
        self.slaves, self.since, self.sent = Slaves(plant), time.monotonic(), 0.0

    def handle(self, topic, raw):
        """处理一条 MQTT 消息。内容不对就不理它，不能让一条坏消息把仿真弄停"""
        try:
            m = json.loads(raw)
            kind, zone = m.get('type'), int(m.get('zone', 0))
            if topic == 'car/goal' and 0 <= zone <= Z:
                self.plant.car.go(max(int(m['t']), self.plant.t - 2), zone, int(m['id']))        # 消息在路上耽误一会儿不要紧，按派车的时刻算
            elif topic == 'sim' and kind == 'speed':
                self.speed = float(np.clip(m['value'], 0, 60))
            elif topic == 'sim' and 1 <= zone <= Z and kind in ('door', 'splash', 'jump', 'mute'):
                if kind == 'jump':
                    self.plant.play('jump', zone, value=float(np.clip(m['value'], -20, 20)))
                elif kind == 'mute':
                    self.slaves.mute[zone] = self.plant.t + int(np.clip(m['minutes'], 1, DAY))
                else:
                    self.plant.play(kind, zone, int(np.clip(m['minutes'], 1, DAY)))
            else:
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            print('看不懂的消息', topic, raw[:200], flush=True)

    def tick(self):
        """走一分钟，把小车的结果和真值发出去"""
        p = self.plant
        result = p.step(self.slaves.u)
        self.slaves.wrote.clear()
        self.since = time.monotonic()
        if result:
            self.bus.send('car/result', tidy(result))
        self.bus.send('truth', p.told())

    def once(self):
        now = time.monotonic()
        while not self.bus.inbox.empty():
            self.handle(*self.bus.inbox.get())
        due = self.since + (1 / self.speed if self.speed else np.inf)
        if now >= due and (self.slaves.ready() or now >= max(due, self.since + WAIT)):
            self.tick()
        if now - self.sent >= 0.2:
            self.sent, part = now, min(0.99, (now - self.since) * self.speed)
            x, v, what = self.plant.car.at(self.plant.t + part)
            job = self.plant.car.job or {}
            self.bus.send('car/state', dict(tidy(dict(t=self.plant.t + part, x=x, v=v)), state=what, zone=job.get('zone', 0), id=job.get('id', 0)), 0)
        self.line.swap(self.slaves, min(0.05, max(0.0, due - now)) or 0.005)


if __name__ == '__main__':
    a = argparse.ArgumentParser(description='大棚和小车的仿真程序')
    a.add_argument('--seed', type=int, default=1, help='换一个数，天气、作物、故障都不同')
    a.add_argument('--speed', type=float, default=1, help='一秒走几个仿真分钟')
    a.add_argument('--days', type=int, default=60, help='准备多少天的天气，走完了从头再来')
    a.add_argument('--summer', action='store_true', help='夏天')
    a.add_argument('--start', type=int, default=DAY + 480, help='先由电脑照看多少分钟，再从今天的这个钟点交给 ESP32，默认一天零 8 小时')
    a.add_argument('--id', default='1', help='棚号，要和 ESP32 里的一样')
    a.add_argument('--resume', help='接着 pc.history 算好的历史往下走，先把历史发给后端')
    a.add_argument('--serial', default='127.0.0.1:5020', help='ESP32 的串口接在哪个 TCP 端口')
    a.add_argument('--mqtt', default='127.0.0.1:1883', help='MQTT 服务器')
    a = a.parse_args()
    (h1, p1), (h2, p2) = (x.rsplit(':', 1) for x in (a.serial, a.mqtt))
    if a.resume:
        with open(a.resume, 'rb') as f:
            old = pickle.load(f)
        plant = old['plant']
    else:
        plant = Plant(a.seed, a.days, a.summer, base=today() - a.start // DAY * DAY)
        warm(plant, a.start)
    world = World(plant, Line(h1, int(p1)), Mqtt(h2, int(p2), a.id), a.speed)
    if a.resume:
        world.slaves.u[:] = old['u']
        world.bus.replay(old['said'])                                    # 发完才接串口，ESP32 才知道现在几点，所以不会插到历史中间
    print(f'{a.id} 号棚开始了，一秒走 {a.speed:g} 分钟。按 Ctrl+C 停', flush=True)
    try:
        while True:
            world.once()
    except KeyboardInterrupt:
        pass
