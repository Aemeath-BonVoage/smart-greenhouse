"""大棚与巡检小车的仿真程序：在 Modbus 总线上模拟全部从站，在 MQTT 上模拟小车。接口见 docs/protocol.md。

    python plant.py                       每秒推进 1 个仿真分钟
    python plant.py --speed 0.5 --seed 7  仿真速度减半，更换气象和故障序列
    python plant.py --help                全部选项

每个仿真分钟均等待控制器写回开度后再推进，因此相同种子的结果可复现。收到控制器的首个请求后开始计时，控制器无响应时最多等待 WAIT 秒，随后按原开度继续。
"""
import argparse
import json
import os
import pickle
import queue
import socket
import threading
import time
from datetime import date
import numpy as np
from params import *
from controller import Controller
from house import House, hs, ppm
from sensors import Sensors
from sim import draw

WAIT = 3.0                                                               # 等待控制器的最长时间 s
FAST = 20                                                                # 快速推进时的仿真速度，仿真分钟/秒
METERS = CAR_SPEED * 60                                                  # 小车每分钟的行驶距离 m
NEW = 0.8                                                                # 更换后的湿度传感器的偏差 %RH，在允许误差 ±1 %RH 以内


class Cart:
    """自主巡检小车：沿地面过道行驶，无导轨；到达测点后停留 3 min，测量该分区的湿度和 CO2。

    调度与 car.py 一致，但位置连续变化，供网页端绘制动画。途中遇人停车避让，占用每次行程预留的 1 min。
    """
    def __init__(self, own, jitter, seed=0, base=0):
        self.own, self.jitter, self.rng, self.base = own, jitter, np.random.default_rng(seed), base
        self.legs, self.job, self.past = [], None, []                    # 行程、当前任务、最近 3 min 各分区的真值
        self.end = 0.0, 'dock'                                           # 行程结束后的位置和状态

    def at(self, t):
        """t 时刻（仿真分钟，可为小数）的位置 m、速度 m/s 和状态"""
        for a, b, x0, x1, what in self.legs:
            if t < b:
                return x0 + (x1 - x0) * max(0.0, t - a) / (b - a), (x1 - x0) / (b - a) / 60, what
        return self.end[0], 0.0, self.end[1]

    def go(self, t, zone, id=0):
        """于 t 时刻出发前往 zone 区（1～4），0 表示返回充电点"""
        x, self.legs = self.at(t)[0], []
        to = ZONE_X[zone - 1] if zone else 0.0
        drive, what = abs(to - x) / METERS, 'drive' if zone else 'back'

        def leg(b, x1, what):
            a, x0 = (self.legs[-1][1], self.legs[-1][3]) if self.legs else (t, x)
            if b > a:
                self.legs.append((a, b, x0, x1, what))
        stop, late = self.rng.uniform(0.2, 0.8), self.rng.uniform(0.2, 0.7) * (self.rng.uniform() < 0.3) * (drive > 0.3)
        leg(t + stop * drive, x + stop * (to - x), what)
        leg(t + stop * drive + late, x + stop * (to - x), 'wait')        # 停车避让
        leg(t + drive + late, to, what)
        self.job, self.end = None, (0.0, 'dock')
        if zone:
            done = t + max(1, int(np.ceil(drive))) + EXTRA_MIN + STOP_MIN
            leg(done - STOP_MIN, to, 'align')                            # 对准测点
            leg(done, to, 'measure')
            self.job, self.end = dict(id=id, zone=zone, done=done), (to, 'idle')

    def minute(self, t, truth):
        """大棚推进至 t：记录真值；测量完成时返回结果，否则返回 None"""
        self.past = (self.past + [truth])[-STOP_MIN:]
        if not self.job or t < self.job['done']:
            return None
        z, job, self.job = self.job['zone'] - 1, self.job, None
        T, rh, co2 = np.mean(self.past, 0)[:, z]
        rh, co2 = (rh, co2) + self.own + self.jitter[(t - self.base) % len(self.jitter)][:, z]
        return {'id': job['id'], 'zone': job['zone'], 'from': t - STOP_MIN + 1, 'to': t, 'T': T, 'RH': rh, 'CO2': co2}


class Plant:
    """一座大棚、四套固定传感器和一辆小车，步长 1 min。种子和开度相同时，结果与 sim.run 一致。

    控制器只能获取 read（读数）和小车的测量结果。truth（真值）仅用于绘制对比图。base 为起始日 0 点对应的分钟数，时间 t 由此起算。
    faults 为 False 时，传感器无偏差，也没有开门和洒水扰动；此时可由 drift 指定各分区传感器的漂移，字段 b0、b_end、c_end、t0、dur 的含义见 Sensors。
    """
    def __init__(self, seed=1, days=60, summer=False, wide=1.0, day_err=0.0, faults=True, base=0, drift=None):
        d = draw([seed], days, summer=summer, wide=wide)
        self.n, self.t, self.base, self.To, self.Ho, self.G = days * DAY, base, base, d['To'], d['Ho'], d['G']
        fault = d['fault'] if faults else drift and dict({k: np.full((1, Z), v, float) for k, v in drift.items()}, jz=np.zeros(1, int), jt=0, jump=0.0)
        self.house, self.sensors = House((1, Z), **d['house'], summer=summer, day_err=day_err), Sensors(d['noise'], fault)
        self.car, self.shift = Cart(d['own'][0], d['jitter'][:, :, 0], seed, base), np.zeros(Z)
        self.events = []                                                 # 开门、洒水扰动：（类型，分区，起始时刻，结束时刻）
        if faults:
            for kind, long in (('door', 60), ('splash', 20)):
                z, t = d[kind]
                self.events.append((kind, int(z[0]) + 1, base + int(t[0]), base + int(t[0]) + long))
        self.look()

    @property
    def i(self):
        """自仿真开始经过的分钟数，用于索引气象和故障序列"""
        return self.t - self.base

    def look(self):
        """更新当前的读数和真值，返回小车的测量结果（无结果时为 None）"""
        i, s = self.i % self.n, self.sensors.read(self.i, self.house)
        self.read = dict(T=s['yT'][0], RH=s['y'][0] + self.shift, CO2=s['yC'][0], soil=s['soil'][0])
        self.truth = dict(T=self.house.T[0], RH=s['rh'][0], CO2=s['C'][0], soil=100 * self.house.W[0] / SOIL)
        self.out = dict(T=self.To[i, 0], RH=100 * self.Ho[i, 0] / hs(self.To[i, 0]), G=self.G[i, 0])
        return self.car.minute(self.t, np.stack([self.truth[k] for k in ('T', 'RH', 'CO2')]))

    def told(self):
        """本分钟的 truth 消息"""
        return dict(t=self.t, zones=[tidy({k: v[z] for k, v in self.truth.items()}) for z in range(Z)])

    def step(self, u):
        """设备以开度 u（4 个分区 × 8 种设备，0～1）运行 1 min，时间加 1，返回小车的测量结果"""
        i, extra = self.i % self.n, dict(door=np.zeros((1, Z)), splash=np.zeros((1, Z)))
        for kind, z, a, b in self.events:
            if a <= self.t < b:
                extra[kind][0, z - 1] = dict(door=4e-3, splash=2.5e-5)[kind]
        self.house.advance({d: np.asarray(u, float)[None, :, j] for j, d in enumerate(DEV)},
                           self.G[i, 0], self.To[i, 0], self.Ho[i, 0], extra['door'], extra['splash'])
        self.t += 1
        return self.look()

    def play(self, kind, zone, minutes=0, value=0):
        """注入扰动，用于演示：开门 door、洒水 splash、湿度传感器偏差突变 jump（重复触发不累加）、更换湿度传感器 swap"""
        if kind == 'jump':
            self.shift[zone - 1] = value
        elif kind == 'swap':
            self.sensors.renew(zone - 1)
            self.shift[zone - 1] = NEW
        else:
            self.events = [e for e in self.events if e[3] > self.t] + [(kind, zone, self.t, self.t + minutes)]


def today():
    """当日 0 点自 1970 年起算的分钟数"""
    return (date.today() - date(1970, 1, 1)).days * DAY


def warm(plant, until):
    """ESP32 接管前，由 Python 版控制器运行 until 分钟，使演示从已受控的状态开始"""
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
    """将数值编码为寄存器字节，高字节在前。超出范围时限幅；以 (x,) 传入的数为有符号数，用补码表示"""
    return b''.join((int(np.clip(np.round(x), -32768 if signed else 0, 32767 if signed else 65535)) & 0xFFFF).to_bytes(2, 'big')
                    for x, signed in ((x, False) if np.isscalar(x) else (x[0], True) for x in v))


class Slaves:
    """Modbus 从站：1～4 对应四个分区，5 为室外气象站。feed 接收字节流，返回响应字节。

    串口字节流没有报文边界：报文不完整时先缓存；CRC 校验失败时后移一个字节重新同步，不作响应，与实际设备一致。
    主站收到响应或超时后才发送下一请求，因此一次收到多个请求时均予执行，但仅响应最后一个。
    """
    def __init__(self, plant):
        self.plant, self.buf, self.u = plant, b'', np.zeros((Z, 8))
        self.wrote, self.mute = set(), {}                                # 本分钟已写入开度的分区；模拟通信中断的从站及其截止时刻
        self.asked = False                                               # 是否收到过控制器的请求

    def silent(self, a):
        return self.mute.get(a, 0) > self.plant.t

    def act(self, kind, zone, minutes=0, value=0):
        """触发一次扰动：mute 为通信中断，swap 为更换湿度传感器，期间该分区通信中断；其余见 Plant.play"""
        if kind in ('mute', 'swap'):
            self.mute[zone] = max(self.mute.get(zone, 0), self.plant.t + minutes)
        if kind != 'mute':
            self.plant.play(kind, zone, minutes, value)

    def ready(self):
        """可响应的分区是否均已写入开度"""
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
            self.buf, self.asked, out = self.buf[n:], True, b''
            if 1 <= f[0] <= Z + 1 and not self.silent(f[0]):
                r = f[:1] + self.answer(f[0], f[1], f[2] << 8 | f[3], f[4] << 8 | f[5], f[6:-2])
                out = r + crc16(r)
        return out

    def inputs(self, a):
        p, o = self.plant, self.plant.out
        if a > Z:
            return words((o['T'] * 100,), o['RH'] * 100, o['G'] * 10, p.t >> 16, p.t & 0xFFFF)
        r = {k: v[a - 1] for k, v in p.read.items()}
        return words((r['T'] * 100,), min(r['RH'], 100) * 100, r['CO2'] * 10, r['soil'] * 100)

    def answer(self, a, fc, reg, n, body):
        def refuse(code):                                                # Modbus 异常码：01 非法功能，02 非法数据地址，03 非法数据值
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


# ---- 通信与主循环 ----
class Tcp:
    """QEMU 将 ESP32 的串口 1 映射到本机的一个 TCP 端口，此处作为客户端连接"""
    def __init__(self, at):
        host, port = at.rsplit(':', 1)
        self.s = socket.create_connection((host, int(port)), 0.5)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.write, self.close = self.s.sendall, self.s.close

    def read(self, wait):
        """最多等待 wait 秒，返回收到的字节，超时返回空字节串"""
        self.s.settimeout(max(wait, 1e-3))
        try:
            data = self.s.recv(4096)
        except TimeoutError:
            return b''
        if not data:
            raise ConnectionError
        return data


class Com:
    """实物开发板的串口 1 经 USB 转 TTL 模块接入电脑"""
    def __init__(self, at):
        import serial
        self.s = serial.serial_for_url(at, 115200, timeout=0.05)
        for _ in range(100):                                             # 丢弃打开串口前积压的请求，直至线路静默
            if not self.s.read(4096):
                break
        self.s.timeout = 0.005                                           # 每次调整超时均会重新配置串口，因此固定为较小值，由 read 控制总时长
        self.write, self.close = self.s.write, self.s.close

    def read(self, wait):
        end = time.monotonic() + wait
        while not (data := self.s.read(1)) and time.monotonic() < end:
            pass
        return data and data + self.s.read(self.s.in_waiting)


class Line:
    """与 ESP32 串口 1 的连接，断开后每秒重连。at 为“地址:端口”时连接 QEMU，为 COM7 等串口名时连接实物开发板"""
    def __init__(self, at):
        self.at, self.s, self.next = at, None, 0.0

    def swap(self, slaves, wait):
        """最多等待 wait 秒，收到请求后由从站响应"""
        if not self.s:
            if time.monotonic() < self.next:
                return time.sleep(min(wait, 0.05))
            try:
                self.s = (Tcp if ':' in self.at and '//' not in self.at else Com)(self.at)
                print('串口已连接', flush=True)
            except OSError as e:
                if not self.next:
                    print(f'串口 {self.at} 暂时无法连接，每秒重试一次：{e}', flush=True)
                self.next = time.monotonic() + 1
                return
        try:
            if data := self.s.read(wait):
                self.s.write(slaves.feed(data))
            elif wait >= 0.02:
                slaves.buf = b''                                         # 总线静默超时，丢弃不完整的报文
        except OSError:
            print('串口已断开', flush=True)
            self.s.close()
            self.s, slaves.buf, self.next = None, b'', time.monotonic() + 1


class Mqtt:
    """大棚与小车作为两台独立设备分别连接 MQTT 服务器，以便区分各自的在线状态。收到的消息存入 inbox，由主循环处理"""
    def __init__(self, host, port, id='1'):
        self.inbox, self.root, self.met, self.past = queue.SimpleQueue(), f'greenhouse/{id}/', threading.Event(), False
        self.sim, self.car = self.join(host, port, id, 'sim', 'sim'), self.join(host, port, id, 'car', 'car/goal')

    def join(self, host, port, id, who, topic):
        import paho.mqtt.client as mqtt
        c, online = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f'{who}-{id}'), f'{self.root}online/{who}'
        if os.getenv('GH_MQTT_USER'):
            c.username_pw_set(os.environ['GH_MQTT_USER'], os.getenv('GH_MQTT_PASSWORD'))
        c.will_set(online, '0', 1, True)

        def hello(c, *_):
            c.subscribe(self.root + topic, 1)
            c.publish(online, '2' if self.past and who == 'sim' else '1', 1, True)
            if who == 'sim':
                self.met.set()
        c.on_connect = hello
        c.on_message = lambda c, _, m: self.inbox.put((m.topic.removeprefix(self.root), m.payload))
        c.max_inflight_messages_set(500)
        c.connect_async(host, port, 15)
        c.loop_start()
        return c

    def send(self, topic, data, qos=1):
        who = self.car if topic.startswith('car/') else self.sim
        who.publish(self.root + topic, json.dumps(data, ensure_ascii=False, separators=(',', ':')), qos)

    def replay(self, said):
        """连接后依次发送历史消息，待服务器确认后返回。发送期间 online/sim 置为 2，后端据此不推送历史报警"""
        self.met.wait()
        self.past = True
        self.sim.publish(self.root + 'online/sim', '2', 1, True)
        for topic, data in said:
            last = self.sim.publish(self.root + topic, json.dumps(data, ensure_ascii=False, separators=(',', ':')), 1)
        self.past = False
        self.sim.publish(self.root + 'online/sim', '1', 1, True)
        last.wait_for_publish(60)


def tidy(d):
    """浮点数保留两位小数，整数和字符串保持不变"""
    return {k: v if isinstance(v, (int, str)) else round(float(v), 2) for k, v in d.items()}


class World:
    """主循环：大棚、串口、MQTT。speed 为仿真速度，即每秒推进的仿真分钟数，0 表示暂停；ahead 为启动后快速推进的分钟数"""
    def __init__(self, plant, line, bus, speed=1.0, ahead=0):
        self.plant, self.line, self.bus, self.speed, self.usual = plant, line, bus, speed, plant.t + ahead
        self.slaves, self.since, self.sent = Slaves(plant), time.monotonic(), 0.0

    def handle(self, topic, raw):
        """处理一条 MQTT 消息。格式错误的消息仅记录并忽略，不影响仿真运行"""
        try:
            m = json.loads(raw)
            kind, zone = m.get('type'), int(m.get('zone', 0))
            if topic == 'car/goal' and 0 <= zone <= Z:
                self.plant.car.go(max(int(m['t']), self.plant.t - 2), zone, int(m['id']))        # 按派车时刻起算，最多补偿 2 min 的传输延迟
            elif topic == 'sim' and kind == 'speed':
                self.speed = float(np.clip(m['value'], 0, 60))
            elif topic == 'sim' and 1 <= zone <= Z and kind == 'jump':
                self.slaves.act(kind, zone, value=float(np.clip(m['value'], -20, 20)))
            elif topic == 'sim' and 1 <= zone <= Z and kind in ('door', 'splash', 'mute', 'swap'):
                self.slaves.act(kind, zone, int(np.clip(m['minutes'], 1, DAY)))
            else:
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            print('无法解析的消息', topic, raw[:200], flush=True)

    def tick(self):
        """推进 1 min，发布小车的测量结果和真值"""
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
        speed = self.speed if self.plant.t >= self.usual else FAST
        if not self.slaves.asked:                                        # 收到控制器的首个请求前，时间不推进
            self.since = now
        due = self.since + (1 / speed if speed else np.inf)
        if now >= due and (self.slaves.ready() or now >= max(due, self.since + WAIT)):
            self.tick()
        if now - self.sent >= 0.2:
            self.sent, part = now, min(0.99, (now - self.since) * speed)
            x, v, what = self.plant.car.at(self.plant.t + part)
            job = self.plant.car.job or {}
            self.bus.send('car/state', dict(tidy(dict(t=self.plant.t + part, x=x, v=v)), state=what, zone=job.get('zone', 0), id=job.get('id', 0)), 0)
        self.line.swap(self.slaves, min(0.05, max(0.0, due - now)) or 0.005)


if __name__ == '__main__':
    a = argparse.ArgumentParser(description='大棚与巡检小车的仿真程序')
    a.add_argument('--seed', type=int, default=1, help='随机种子，决定气象、作物和故障')
    a.add_argument('--speed', type=float, default=1, help='仿真速度，即每秒推进的仿真分钟数')
    a.add_argument('--days', type=int, default=60, help='气象序列的天数，用尽后循环使用')
    a.add_argument('--summer', action='store_true', help='夏季工况')
    a.add_argument('--start', type=int, default=DAY + 480, help='由 Python 版控制器预先运行的分钟数，结束时刻即当日交由 ESP32 接管的时刻，默认 1 天 8 小时')
    a.add_argument('--id', default='1', help='棚号，须与 ESP32 中的一致')
    a.add_argument('--resume', help='从 pc.history 生成的历史文件继续仿真，并先将历史数据发送至后端')
    a.add_argument('--ahead', type=int, default=0, help='启动后快速推进的分钟数，随后按设定的速度运行')
    a.add_argument('--serial', default='127.0.0.1:5020', help='ESP32 的串口 1：QEMU 为 TCP 地址，实物开发板为 USB 转 TTL 模块的串口名，如 COM7')
    a.add_argument('--mqtt', default='127.0.0.1:1883', help='MQTT 服务器地址')
    a = a.parse_args()
    host, port = a.mqtt.rsplit(':', 1)
    if a.resume:
        with open(a.resume, 'rb') as f:
            old = pickle.load(f)
        plant = old['plant']
    else:
        plant = Plant(a.seed, a.days, a.summer, base=today() - a.start // DAY * DAY)
        warm(plant, a.start)
    world = World(plant, Line(a.serial), Mqtt(host, int(port), a.id), a.speed, a.ahead)
    if a.resume:
        world.slaves.u[:] = old['u']
        world.bus.replay(old['said'])                                    # 发送完毕后才连接串口。ESP32 由总线获取时间，因此其消息不会插入历史数据
    print(f'{a.id} 号大棚仿真已启动，每秒推进 {a.speed:g} 个仿真分钟，按 Ctrl+C 停止', flush=True)
    try:
        while True:
            world.once()
    except KeyboardInterrupt:
        pass
