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

    k 是可以校准的 3 个系数，没校准时是 1、1、0：
        k[0]  蒸腾      k[1]  风机和侧窗的通风      k[2]  蒸腾随光变多少：光越强，叶片的气孔开得越大
    S 是模型水汽对这 3 个系数的灵敏度，跟着模型一起往前算。
    """
    LIMIT, TIMES = 2.5, 4.0                                              # 15 分钟里至少变这么多 %RH、又比平时大这么多倍才报警

    def __init__(self, H):
        one = np.ones_like(H)
        self.H, self.k, self.S, self.sat = H.copy(), np.stack([one, one, 0 * one]), np.zeros((3,) + H.shape), None
        self.resid = np.zeros((15,) + H.shape)                           # 最近 15 分钟“读数 - 模型”
        self.usual, self.quiet = 0 * one, np.zeros(H.shape, int)         # 平时跳变的方差；报警以后到什么时候之前不再报

    def advance(self, yT, u, G, Ho):
        """往前走一分钟。灵敏度只算本区的，经邻区绕回来的那点影响不算"""
        sat, q, (a, c, g) = hs(yT), FAN * u['fan'] + WINDOW * u['window'], self.k
        light = G * (1 - SHADE * u['shade']) + LAMP / PAR * u['lamp']
        phi = light / (light + 150) - 0.3                                # 减去一天的平均，免得和 a 分不开
        e, v = (a + g * phi) * CEV * F_EV, c * q + F_LEAK * LEAK
        dH = e * (sat - self.H) + MIST * u['mist'] - v * (self.H - Ho)
        x = MIX_V * np.diff(self.H, axis=-1)                             # 相邻两区换气
        dH[..., :-1] += x
        dH[..., 1:] -= x
        ev = CEV * F_EV * (sat - self.H)
        w = e + v + MIX_V * np.array([1, 2, 2, 1])                       # 本区的变化被冲淡得多快；两头 1 个邻居，中间 2 个
        self.S += DT / CH * (np.stack([ev, -q * (self.H - Ho), ev * phi]) - w * self.S)
        self.H += DT / CH * dH

    def shift(self, at, d):
        """系数改了 d，水汽和最近的差值都跟着挪，好像一直用的就是新系数"""
        dH = (self.S[(slice(None),) + at] * d).sum(0)
        self.k[(slice(None),) + at] += d
        self.H[at] += dH
        self.resid[(slice(None),) + at] -= 100 * dH / self.sat[at]

    def compare(self, i, y, yT):
        """记下这一分钟的“读数 - 模型”，返回哪些区突然变了（报警），以及最近 5 分钟比之前 10 分钟变了多少"""
        self.sat = hs(yT)
        self.resid[i % 15] = y - 100 * self.H / self.sat
        k = [(i - j) % 15 for j in range(15)]
        jump = self.resid[k[:5]].mean(0) - self.resid[k[5:]].mean(0)
        limit = np.maximum(self.LIMIT, self.TIMES * np.sqrt(self.usual))
        ring = (np.abs(jump) > limit) & (i > self.quiet) & (i > 60)
        self.quiet[ring] = i + 45
        if i >= 14:
            self.usual += (np.minimum(np.abs(jump), limit) ** 2 - self.usual) / min(i - 13, DAY)
        return ring, jump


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

    每区用扩展卡尔曼滤波估计 4 个数：湿度读偏 b 和模型的 3 个系数。C 是它们的协方差。
        每 15 分钟：  读数 - 模型 = b + 灵敏度 * 系数的误差 + 模型自己的误差（方差至少 RM）
        小车测完：    m = b + 噪声（方差 R）
    固定传感器平时的读数用来校准模型，小车去现场给读偏定准，校准后的模型再盯着传感器，b 的方差长得慢，就不用老派车。
    模型靠不靠得住，看“读数 - 模型”最近一天的波动，先扣掉“系数还没学准”本来就会造成的那部分。剩下的按最坏情况算：
    误差一整天都朝一边偏，一天 96 个数只顶 1 个用，所以方差取它的 96 倍。模型差得远时等于不信它，剩下的就和 Car 一样。
    CO2 没有模型帮忙，仍按基本办法修正。QA、RM 和 th 在另外的仿真上选，不用正式对比的那些。
    """
    QA, RM, SD = 0.005 ** 2 / DAY, 30.0, 0.15                            # 系数每分钟的方差；模型误差的方差；系数一开始可能差多少

    def __init__(self, shape, own, th=1.2, **kw):
        super().__init__(shape, own, th)
        self.C = np.zeros((4, 4) + shape)
        self.C[0, 0] = 4.0
        for j in (1, 2, 3):
            self.C[j, j] = self.SD ** 2
        self.mean, self.var = np.zeros(shape), np.full(shape, 4.0)       # “读数 - 模型”最近一天的平均，和说不清来源的方差

    def wait(self, alarm):
        self.P += self.Q                                                 # P 只管 CO2
        self.C[0, 0] += self.Q
        for j in (1, 2, 3):
            self.C[j, j] += self.QA
        self.C[0, 0][alarm] += 25.0

    def watch(self, i, model):
        if i % 15 != 14 or i <= 60:
            return
        C, ok = self.C, self.C[0, 0] <= 20                               # 刚报警、还没核实的区先不学
        e = model.resid.mean(0) - self.b[0]
        h = np.concatenate([np.ones((1,) + e.shape), 100 * model.S / model.sat])
        Ch = np.einsum('ij...,j...->i...', C, h)
        known = np.einsum('i...,ij...,j...->...', h[1:], C[1:, 1:], h[1:])           # 系数还没学准，本来就该有这么大的误差
        d = (e - self.mean) * ok
        self.mean += d / 96
        self.var += (d ** 2 - known - self.var) * ok / 96
        K = Ch / ((h * Ch).sum(0) + np.maximum(self.RM, 96 * self.var)) * ok
        C -= K[:, None] * Ch[None]
        self.b[0] += K[0] * e
        model.shift((slice(None), slice(None)), K[1:] * e)

    def learn(self, k, z, m, model):
        c = self.C[:, 0, k, z].copy()
        K = c / (c[0] + self.R)
        self.C[:, :, k, z] -= np.outer(K, c)
        d = K * (m[0] - self.b[0, k, z])
        self.b[0, k, z] += d[0]
        model.shift((k, z), d[1:])
        g = self.P[k, z] / (self.P[k, z] + self.R)
        self.b[1, k, z] += g * (m[1] - self.b[1, k, z])
        self.P[k, z] *= 1 - g

    def want(self):
        return self.C[0, 0] > self.th

    def pick(self, k, want):
        c = self.C[0, 0, k]
        if c.max() > 5:
            return int(np.argmax(c))
        w = np.nonzero(want)[0]
        return int(w[np.argmin(np.abs(ZONE_X[w] - self.x[k]))])


FIX = {'none': NoFix, 'model': ModelOnly, 'round': RoundCar, 'need': Car, 'joint': JointCar}
