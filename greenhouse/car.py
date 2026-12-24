"""小车和核对办法：小车去现场测，修正固定传感器的读偏。

每种办法都是一个类，对外只有两样东西：
    b      对读偏的估计，形状 (2, S, Z)：湿度 %RH，CO2 ppm。控制器用“读数 - b”
    step   每分钟调用一次
想加新的核对办法，继承 Car，改 wait（时间过去后有多没把握）、learn（测完一次怎么更新）、want（哪些区该去）就行。
"""
import numpy as np
from params import *
from house import hs


class Model:
    """控制程序里自带的大棚模型：只算水汽，用来和湿度读数比。

    a、c 是蒸腾和通风系数，没校准时都是 1。Sa、Sc 是模型水汽对 a、c 的灵敏度，跟着模型一起往前算。
    """
    def __init__(self, H):
        self.H, self.a, self.c = H.copy(), np.ones_like(H), np.ones_like(H)
        self.Sa, self.Sc, self.sat = np.zeros_like(H), np.zeros_like(H), None
        self.resid = np.zeros((15,) + H.shape)                           # 最近 15 分钟“读数 - 模型”

    def advance(self, yT, u, Ho):
        sat, q, e = hs(yT), FAN * u['fan'] + WINDOW * u['window'], self.a * CEV * F_EV
        v = self.c * q + F_LEAK * LEAK
        dSa = CEV * F_EV * (sat - self.H) - (e + v) * self.Sa
        dSc = -q * (self.H - Ho) - (e + v) * self.Sc
        self.H += DT / CH * (e * (sat - self.H) + MIST * u['mist'] - v * (self.H - Ho))
        self.Sa += DT / CH * dSa
        self.Sc += DT / CH * dSc

    def compare(self, i, y, yT):
        """记下这一分钟的“读数 - 模型”，返回最近 5 分钟比之前 10 分钟变了多少"""
        self.sat = hs(yT)
        self.resid[i % 15] = y - 100 * self.H / self.sat
        k = [(i - j) % 15 for j in range(15)]
        return self.resid[k[:5]].mean(0) - self.resid[k[5:]].mean(0)


class NoFix:
    """不处理"""
    alarms = False                                                       # 用不用报警

    def __init__(self, shape, own, **kw):
        self.b, self.visits, self.dist = np.zeros((2,) + shape), np.zeros(shape[0]), np.zeros(shape[0])

    def step(self, i, diff, noise, alarm, jump, model):
        pass


class ModelOnly(NoFix):
    """只靠模型修正：读偏 = “读数 - 模型”的缓慢平均；突然变化时一次改到位"""
    alarms = True

    def step(self, i, diff, noise, alarm, jump, model):
        self.b[0] += DT / 21600 * (model.resid[i % 15] - self.b[0])
        self.b[0][alarm] += jump[alarm]


class Car(NoFix):
    """小车按需核对：一维卡尔曼滤波。P 是估计的方差，越大越没把握；P 超过 th 就派车"""
    alarms, R, Q = True, 0.1, 0.9 / 720                                  # R 小车一次测量的方差，Q 读偏每分钟的方差

    def __init__(self, shape, own, th=1.0, **kw):
        super().__init__(shape, own)
        S = shape[0]
        self.own, self.th = own, np.broadcast_to(np.asarray(th, float), (S,))[:, None]
        self.P = np.full(shape, 4.0)
        self.x, self.goal, self.done = np.zeros(S), np.full(S, -1), np.zeros(S, int)      # 位置，要去的区，测完的时刻

    # ---- 估计 ----
    def wait(self, alarm):
        self.P += self.Q                                                 # 不去测，把握就慢慢变小
        self.P[alarm] = 25.0

    def watch(self, i, model):
        """两次出车之间还能用上的信息。基本办法没有"""

    def learn(self, k, z, m, model):
        """第 k 次仿真的 z 区测完，m 是测出的（湿度读偏，CO2 读偏）"""
        K = self.P[k, z] / (self.P[k, z] + self.R)
        self.b[:, k, z] += K * (m - self.b[:, k, z])
        self.P[k, z] *= 1 - K

    def want(self):
        return self.P > self.th

    def pick(self, k, want):
        if self.P[k].max() > 5:                                          # 有报警，先去报警的区
            return int(np.argmax(self.P[k]))
        c = np.nonzero(want)[0]                                          # 其余挑最近的
        return int(c[np.argmin(np.abs(ZONE_X[c] - self.x[k]))])

    # ---- 走车 ----
    def step(self, i, diff, noise, alarm, jump, model):
        """diff：最近 3 分钟“固定传感器 - 现场真值”；noise：小车自己的测量噪声；own：小车传感器自己的偏差"""
        self.wait(alarm)
        self.watch(i, model)
        for k in np.nonzero((self.goal >= 0) & (self.done == i))[0]:     # 测完：和固定传感器同一段时间的平均值比
            z = self.goal[k]
            self.learn(k, z, diff[:, :, k, z].mean(0) - self.own[k] - noise[:, k, z], model)
            self.goal[k] = -1
        self.go(i)

    def go(self, i):
        if i <= 30:
            return
        idle, want = self.goal < 0, self.want()
        busy = want.any(1)
        for k in np.nonzero(idle & ~busy & (self.x != 0))[0]:            # 没活就回充电点
            self.dist[k] += self.x[k]
            self.x[k] = 0.0
        for k in np.nonzero(idle & busy)[0]:
            z = self.pick(k, want[k])
            d = abs(ZONE_X[z] - self.x[k])
            self.goal[k], self.x[k] = z, ZONE_X[z]
            self.done[k] = i + max(1, int(np.ceil(d / CAR_SPEED / 60))) + EXTRA_MIN + STOP_MIN
            self.dist[k] += d
            self.visits[k] += 1


class RoundCar(Car):
    """小车定时巡检：每隔 every_h 小时把 4 个区走一圈"""
    alarms = False

    def __init__(self, shape, own, every_h=12, **kw):
        super().__init__(shape, own)
        self.every, self.queue = int(every_h * 60), [[] for _ in range(shape[0])]

    def go(self, i):
        if i and i % self.every == 0:
            self.queue = [[0, 1, 2, 3] if x < 24 else [3, 2, 1, 0] for x in self.x]
        super().go(i)

    def want(self):
        w = np.zeros(self.P.shape, bool)
        for k, q in enumerate(self.queue):
            if q:
                w[k, q[0]] = True
        return w

    def pick(self, k, want):
        return self.queue[k].pop(0)


class JointCar(Car):
    """创新点：小车测一次，同时校准传感器和大棚模型；再由校准后的模型决定什么时候派车。

    每区用扩展卡尔曼滤波估计 3 个数：湿度读偏 b、模型的蒸腾系数 a、通风系数 c。C 是它们的协方差。
        每 15 分钟：  读数 - 模型 = b + (模型湿度对 a 的灵敏度) da + (对 c 的灵敏度) dc + 噪声（方差 RM）
        小车测完：    m = b + 噪声（方差 R）
    小车测过以后 b 准了，a、c 也跟着准；之后模型自己盯着读数，b 的方差长得慢，就不用老派车。
    CO2 没有模型帮忙，仍按基本办法修正。QB、QA、RM 和 th 在另外的仿真上选，不用正式对比的那些。
    """
    QB, QA, RM = 0.45 / 720, 0.02 ** 2 / DAY, 30.0                       # b、a 和 c 每分钟的方差；“读数 - 模型”的方差

    def __init__(self, shape, own, th=0.8, **kw):
        super().__init__(shape, own, th)
        self.C = np.zeros((3, 3) + shape)
        self.C[0, 0], self.C[1, 1], self.C[2, 2] = 4.0, 0.15 ** 2, 0.15 ** 2

    def wait(self, alarm):
        self.P += self.Q                                                 # P 只管 CO2
        self.C[0, 0] += self.QB
        self.C[1, 1] += self.QA
        self.C[2, 2] += self.QA
        self.C[0, 0][alarm] += 25.0

    def watch(self, i, model):
        if i % 15 != 14 or i <= 60:
            return
        C, ok = self.C, self.C[0, 0] <= 20                               # 刚报警、还没核实的区先不学
        h = np.stack([np.ones_like(model.sat), 100 * model.Sa / model.sat, 100 * model.Sc / model.sat])
        Ch = np.einsum('ij...,j...->i...', C, h)
        K = Ch / ((h * Ch).sum(0) + self.RM) * ok
        C -= K[:, None] * Ch[None]
        self.shift(slice(None), K * (model.resid.mean(0) - self.b[0]), model)

    def learn(self, k, z, m, model):
        c = self.C[:, 0, k, z].copy()
        K = c / (c[0] + self.R)
        self.C[:, :, k, z] -= np.outer(K, c)
        self.shift((k, z), K * (m[0] - self.b[0, k, z]), model)
        g = self.P[k, z] / (self.P[k, z] + self.R)
        self.b[1, k, z] += g * (m[1] - self.b[1, k, z])
        self.P[k, z] *= 1 - g

    def shift(self, at, d, model):
        """把三个数的修正量写回去；系数变了，模型的水汽也跟着挪"""
        self.b[0][at] += d[0]
        model.a[at] += d[1]
        model.c[at] += d[2]
        model.H[at] += model.Sa[at] * d[1] + model.Sc[at] * d[2]

    def want(self):
        return self.C[0, 0] > self.th

    def pick(self, k, want):
        c = self.C[0, 0, k]
        if c.max() > 5:
            return int(np.argmax(c))
        w = np.nonzero(want)[0]
        return int(w[np.argmin(np.abs(ZONE_X[w] - self.x[k]))])


FIX = {'none': NoFix, 'model': ModelOnly, 'round': RoundCar, 'need': Car, 'joint': JointCar}
