"""电脑端控制器：按固件的执行顺序读取 5 个从站，经校准、控制计算后写入 4 个分区。算法、Modbus 和消息均使用固件的 C 代码。

用于闭环测试，并为演示生成此前一周的历史数据，见 history。
"""
import ctypes as ct
import numpy as np
import ccore
from ccore import CTRL, CHECK, CHECK_SAVED, SAMPLE, RESULT, EVENTS, GFIX, MINUTE, Say, ptr
from params import *
from plant import Plant, Slaves, tidy, today


class Master:
    """Modbus 主站与控制器。ask：发送请求帧并返回响应帧，无响应时返回空字节串"""
    def __init__(self, ask):
        self.L, self.ask, self.miss = ccore.lib(), ask, np.zeros(Z, int)
        self.c, self.k, self.s, self.e = np.zeros(1, CTRL), np.zeros(1, CHECK), np.zeros(1, SAMPLE), np.zeros(1, EVENTS)
        self.f = np.zeros(1, GFIX)
        self.L.gh_ctrl_init(ptr(self.c))
        self.L.gh_check_init(ptr(self.k))

    def read(self, a, n, fc=4, reg=0):
        """返回（结果码，寄存器值）"""
        f, v = (ct.c_uint8 * 64)(), (ct.c_uint16 * 16)()
        r = self.ask(bytes(f[:self.L.mb_read(f, a, fc, reg, n)]))
        return self.L.mb_parse_read(r, len(r), a, fc, n, v), v[:n]

    def write(self, a, values, reg=0):
        f, n = (ct.c_uint8 * 64)(), len(values)
        r = self.ask(bytes(f[:self.L.mb_write(f, a, reg, n, (ct.c_uint16 * n)(*values))]))
        return self.L.mb_parse_write(r, len(r), a, reg, n)

    def minute(self, result=None, car=True):
        """执行一个控制周期（1 min），返回时间。result：新到的巡检小车测量结果"""
        def signed(x):
            return x - 65536 if x > 32767 else x
        code, w = self.read(5, 5)
        assert code == 0
        s = self.s[0]
        s['t'], s['To'], s['RHo'], s['G'], s['ok'], s['heard'] = w[3] << 16 | w[4], signed(w[0]) / 100, w[1] / 100, w[2] / 10, 0, 0
        for z in range(Z):
            code, v = self.read(z + 1, 4)
            r = np.array([(signed(v[0]) / 100, v[1] / 100, v[2] / 10, v[3] / 100)], SAMPLE['zone'].base)
            ok = code == 0 and self.L.gh_sane(ptr(r))
            self.miss[z] = 0 if ok else self.miss[z] + 1
            s['heard'] |= (code == 0) << z
            if ok:                                                       # 读取失败时保留上一次的读数
                s['zone'][z] = r[0]
                s['ok'] |= 1 << z
        r = np.zeros(1, RESULT)
        if result:
            r[0] = result['id'], result['zone'] - 1, result['from'], result['to'], result['RH'], result['CO2']
        self.L.gh_check_step(ptr(self.k), ptr(self.s), ptr(self.c['u'].copy()), ptr(r) if result else None, car, ptr(self.e))
        self.L.gh_check_fix(ptr(self.k), ptr(self.f))
        self.L.gh_ctrl_step(ptr(self.c), ptr(self.s), ptr(self.f))
        for z in (z for z in range(Z) if s['heard'] >> z & 1):
            self.write(z + 1, np.round(self.c['u'][0, z] * 10000).astype(int).tolist())
        return int(s['t'])

    @property
    def lost(self):
        """连续 3 次读取失败的分区，按位"""
        return int(((self.miss >= 3) << np.arange(Z)).sum())


class Loop:
    """被控对象与控制器直接相连的闭环，不经过网络，按分钟推进。发出的消息存入 log：[(时间, 主题, 内容)…]"""
    def __init__(self, plant):
        self.p, self.slaves, self.result, self.say, self.log = plant, Slaves(plant), None, Say(), []
        self.m = Master(self.slaves.feed)

    def run(self, minutes, car=True, watch=None):
        """运行 minutes 分钟，返回湿度真值，形状 (minutes, 4)。watch：每分钟控制计算完成后、被控对象更新前调用"""
        out, m = [], self.m
        for _ in range(minutes):
            was = m.lost
            t = m.minute(self.result, car)
            m.L.gh_tell_events(self.say.f, None, t, ptr(m.e), was, m.lost)
            for topic, d in self.say.take():
                self.log.append((t, topic, d))
                if topic == 'car/goal':
                    self.p.car.go(d['t'], d['zone'], d['id'])
            if watch:
                watch(t)
            r = self.p.step(self.slaves.u)
            self.result = tidy(r) if r and car else None
            out.append(self.p.truth['RH'])
        return np.array(out)

    def state(self):
        """返回当前分钟的 state 消息"""
        m, now = self.m, np.zeros(1, MINUTE)
        m.L.gh_minute_of(ptr(now), ptr(m.c), ptr(m.f), ptr(m.s), m.lost)
        m.L.gh_tell_state(self.say.f, None, b'state', ptr(now))
        return self.say.take()[-1][1]

    def events(self, kind):
        """返回指定类型的事件：[(时间, 分区, 内容)…]"""
        return [(t, d['zone'], d) for t, topic, d in self.log if topic == 'event' and d['type'] == kind]

    def goals(self):
        """返回派车记录：[(时间, 目标分区)…]，0 表示返回充电点"""
        return [(t, d['zone']) for t, topic, d in self.log if topic == 'car/goal']


# 历史数据中预设的事件：(距今天数, 当日第几分钟, 类型, 分区, 持续分钟数, 偏差突变量)，距今天数为 0 表示今天。类型见 plant.Slaves.act
STORY = [(6, 10 * 60 + 20, 'door', 1, 40, 0), (5, 14 * 60 + 5, 'splash', 4, 25, 0), (4, 9 * 60 + 30, 'jump', 3, 0, 6), (3, 20 * 60 + 10, 'mute', 2, 25, 0),
         (2, 10 * 60, 'swap', 3, 5, 0), (2, 13 * 60, 'door', 1, 30, 0), (1, 16 * 60 + 40, 'splash', 2, 20, 0)]
# 演示用的传感器漂移：9 天内湿度累计偏高 2.4～3.5 %RH，CO2 偏高 80～130 ppm，此后保持不变。湿度传感器在高湿环境中读数偏高，依据见 docs/model.md
DRIFT = dict(b0=(0, 0.3, -0.9, -0.3), b_end=(2.4, 3.5, 2.4, 2.5), c_end=(90, 130, 80, 110), t0=0, dur=9)
MINE = [(420, 18.0, 84.0), (1140, 14.5, 84.0)]                           # 演示用的设定计划：白天 18 ℃，夜间 14.5 ℃


def history(seed=7, days=7, until=8 * 60, today=today(), summer=False, story=STORY, drift=None):
    """生成 days 天前至今天第 until 分钟的历史数据，由电脑端控制器执行控制。返回：

    plant 为运行至该时刻的被控对象，u 为设备开度；said 为期间发出的消息 [(主题, 内容)…]；
    learned 为控制器保存的设定值和偏差估计，可直接写入 ESP32 的 Flash；
    car 为小车轨迹 [(时间, 位置, 速度, 状态, 分区, 任务编号)…]，行驶时每 6 s 一条
    """
    q = Loop(Plant(seed, days=days + 21, summer=summer, faults=False, base=today - days * DAY, drift=drift))
    for k, slot in enumerate(MINE):
        q.m.c['plan'][0, k] = slot
    q.m.c['slots'] = len(MINE)
    what, said, car = {today - d * DAY + m: rest for d, m, *rest in story if d <= days}, [], []

    def watch(t):
        said.extend((topic, d) for topic, d in ((topic, d) for _, topic, d in q.log) if topic == 'event')
        q.log.clear()
        said.append(('state', q.state()))
        said.append(('truth', q.p.told()))
        for j in range(10):
            x, v, doing = q.p.car.at(t + j / 10)
            if not car or car[-1][3] != doing or v:
                car.append((round(t + j / 10, 1), round(float(x), 2), round(float(v), 2), doing, *((q.p.car.job or {}).get(k, 0) for k in ('zone', 'id'))))
        if t in what:
            q.slaves.act(*what[t])
    q.run(days * DAY + until, watch=watch)
    form = dict(control=(ccore.CTRL_SAVED, q.m.L.gh_ctrl_save, q.m.c), check=(CHECK_SAVED, q.m.L.gh_check_save, q.m.k))
    learned = {}
    for name, (kind, save, now) in form.items():
        s = np.zeros(1, kind)
        save(ptr(now), ptr(s))
        learned[name] = s.tobytes()
    return dict(plant=q.p, u=q.slaves.u, said=said, learned=learned, car=car)
