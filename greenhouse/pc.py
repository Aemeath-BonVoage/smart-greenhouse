"""电脑版控制器：照固件的顺序读 5 个从站、核对、控制、写回 4 个区。算法、Modbus、消息都用烧进 ESP32 的那份 C 代码。

测试靠它跑闭环；也用它给演示准备往前一周的历史，见 history。
"""
import ctypes as ct
import numpy as np
import ccore
from ccore import CTRL, CHECK, CHECK_SAVED, SAMPLE, RESULT, EVENTS, GFIX, MINUTE, Say, ptr
from params import *
from plant import Plant, Slaves, tidy, today


class Master:
    """ask：把请求的字节送出去，返回回应的字节，没有回应就返回空的"""
    def __init__(self, ask):
        self.L, self.ask, self.miss = ccore.lib(), ask, np.zeros(Z, int)
        self.c, self.k, self.s, self.e = np.zeros(1, CTRL), np.zeros(1, CHECK), np.zeros(1, SAMPLE), np.zeros(1, EVENTS)
        self.f = np.zeros(1, GFIX)
        self.L.gh_ctrl_init(ptr(self.c))
        self.L.gh_check_init(ptr(self.k))

    def read(self, a, n, fc=4, reg=0):
        """返回（结果码，寄存器）"""
        f, v = (ct.c_uint8 * 64)(), (ct.c_uint16 * 16)()
        r = self.ask(bytes(f[:self.L.mb_read(f, a, fc, reg, n)]))
        return self.L.mb_parse_read(r, len(r), a, fc, n, v), v[:n]

    def write(self, a, values, reg=0):
        f, n = (ct.c_uint8 * 64)(), len(values)
        r = self.ask(bytes(f[:self.L.mb_write(f, a, reg, n, (ct.c_uint16 * n)(*values))]))
        return self.L.mb_parse_write(r, len(r), a, reg, n)

    def minute(self, result=None, car=True):
        """算一分钟，返回时间。result：小车刚发回来的结果"""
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
            if ok:                                                       # 读不到就留着上一次的读数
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
        """连续 3 次读不到的区，按位"""
        return int(((self.miss >= 3) << np.arange(Z)).sum())


class Loop:
    """大棚和控制器直接连在一起，不经过网络，一分钟一分钟地走。发出来的消息都在 log 里：[(时间, 主题, 内容)…]"""
    def __init__(self, plant):
        self.p, self.slaves, self.result, self.say, self.log = plant, Slaves(plant), None, Say(), []
        self.m = Master(self.slaves.feed)

    def run(self, minutes, car=True, watch=None):
        """走这么多分钟，返回真值的湿度，形状 (minutes, 4)。watch：每分钟算完、大棚还没动的时候调用一次"""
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
        """这一分钟的 state"""
        m, now = self.m, np.zeros(1, MINUTE)
        m.L.gh_minute_of(ptr(now), ptr(m.c), ptr(m.f), ptr(m.s), m.lost)
        m.L.gh_tell_state(self.say.f, None, b'state', ptr(now))
        return self.say.take()[-1][1]

    def events(self, kind):
        """某一种事件：[(时间, 区, 内容)…]"""
        return [(t, d['zone'], d) for t, topic, d in self.log if topic == 'event' and d['type'] == kind]

    def goals(self):
        """派车：[(时间, 去哪个区)…]，0 是回充电点"""
        return [(t, d['zone']) for t, topic, d in self.log if topic == 'car/goal']


# 历史里安排的几件事：(往前第几天, 几点几分, 哪一种, 几区, 多少分钟, 读偏多少)。0 是今天
STORY = [(6, 10 * 60 + 20, 'door', 1, 40, 0), (5, 14 * 60 + 5, 'splash', 4, 25, 0), (4, 9 * 60 + 30, 'jump', 3, 0, 6), (3, 20 * 60 + 10, 'mute', 2, 25, 0),
         (2, 13 * 60, 'door', 1, 30, 0), (1, 16 * 60 + 40, 'splash', 2, 20, 0)]
MINE = [(420, 18.0, 84.0), (1140, 14.5, 84.0)]                           # 演示用的设定计划：白天 18 ℃，夜里 14.5 ℃


def history(seed=7, days=7, until=8 * 60, today=today(), summer=False, story=STORY):
    """往前 days 天到今天 until 分钟，由电脑版控制器管着。返回：

    plant 是走到这一刻的大棚；said 是这段时间发过的消息 [(主题, 内容)…]；learned 是控制器存下来的设定和读偏，可以直接放进 ESP32 的 Flash；
    car 是小车走过的地方 [(时间, 位置, 速度, 在干什么, 几区, 任务编号)…]，动的时候每 6 秒一条
    """
    q = Loop(Plant(seed, days=days + 21, summer=summer, faults=False, base=today - days * DAY))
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
            kind, zone, minutes, value = what[t]
            if kind == 'mute':
                q.slaves.mute[zone] = t + minutes
            else:
                q.p.play(kind, zone, minutes, value)
    q.run(days * DAY + until, watch=watch)
    form = dict(control=(ccore.CTRL_SAVED, q.m.L.gh_ctrl_save, q.m.c), check=(CHECK_SAVED, q.m.L.gh_check_save, q.m.k))
    learned = {}
    for name, (kind, save, now) in form.items():
        s = np.zeros(1, kind)
        save(ptr(now), ptr(s))
        learned[name] = s.tobytes()
    return dict(plant=q.p, u=q.slaves.u, said=said, learned=learned, car=car)
