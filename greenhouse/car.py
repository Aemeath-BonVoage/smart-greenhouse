"""巡检小车与传感器校准方法：利用小车的现场测量估计固定传感器的偏差。

每种校准方法为一个类，对外接口如下：
    b      偏差估计，形状 (2, S, Z)：湿度 %RH，CO2 ppm。控制器采用校正值“读数 - b”
    step   每分钟调用一次
新增校准方法时继承 Car，并重写 wait（时间更新）、learn（量测更新）和 want（派车条件）。
"""
import numpy as np
from params import *
from house import hs


class Model:
    """控制器内置的温室模型：仅含水汽平衡，用于计算湿度读数与模型预测的残差。

    k 为 3 个可校准系数，标称值为 1、1、0：
        k[0]  蒸腾      k[1]  风机与侧窗通风      k[2]  蒸腾的光照调制：光照增强时气孔开度增大，蒸腾随之增加
    S 为模型水汽浓度对这 3 个系数的灵敏度，与模型同步递推。
    """
    LIMIT, TIMES = 2.5, 4.0                                              # 突变阈值取 LIMIT（%RH）与突变量最近一天均方根值的 TIMES 倍中的较大者

    def __init__(self, H):
        one = np.ones_like(H)
        self.H, self.k, self.S, self.sat = H.copy(), np.stack([one, one, 0 * one]), np.zeros((3,) + H.shape), None
        self.resid = np.zeros((15,) + H.shape)                           # 最近 15 min 的残差（读数 - 模型），%RH
        self.usual, self.quiet = 0 * one, np.zeros(H.shape, int)         # 残差日常跳变的方差；报警后抑制期的截止时刻

    def advance(self, yT, u, G, Ho):
        """递推 1 min。灵敏度仅计本分区系数的直接影响，忽略经相邻分区耦合的间接影响"""
        sat, q, (a, c, g) = hs(yT), FAN * u['fan'] + WINDOW * u['window'], self.k
        light = G * (1 - SHADE * u['shade']) + LAMP / PAR * u['lamp']
        phi = light / (light + 150) - 0.3                                # 减去日均值，避免 g 与 a 相互耦合而难以辨识
        e, v = (a + g * phi) * CEV * F_EV, c * q + F_LEAK * LEAK
        dH = e * (sat - self.H) + MIST * u['mist'] - v * (self.H - Ho)
        x = MIX_V * np.diff(self.H, axis=-1)                             # 相邻分区间的换气
        dH[..., :-1] += x
        dH[..., 1:] -= x
        ev = CEV * F_EV * (sat - self.H)
        w = e + v + MIX_V * np.array([1, 2, 2, 1])                       # 水汽方程的衰减系数 m/s；相邻分区数：两端为 1，中间为 2
        self.S += DT / CH * (np.stack([ev, -q * (self.H - Ho), ev * phi]) - w * self.S)
        self.H += DT / CH * dH

    def shift(self, at, d):
        """系数修正 d 后，按灵敏度同步修正水汽浓度和近期残差，近似等效于始终采用新系数"""
        dH = (self.S[(slice(None),) + at] * d).sum(0)
        self.k[(slice(None),) + at] += d
        self.H[at] += dH
        self.resid[(slice(None),) + at] -= 100 * dH / self.sat[at]

    def compare(self, i, y, yT):
        """记录本分钟的残差，返回各分区的突变报警标志，以及最近 5 min 与此前 10 min 残差均值之差"""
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
    """不校正：偏差估计恒为 0，作为对照"""
    def __init__(self, shape, own, **kw):
        self.b, self.visits, self.dist = np.zeros((2,) + shape), np.zeros(shape[0]), np.zeros(shape[0])
        self.rings = np.zeros(shape[0])                                  # visits 中由突变报警触发的次数

    def step(self, i, diff, noise, alarm, jump, model):
        pass


class ModelOnly(NoFix):
    """仅模型校正：偏差估计取残差的一阶低通滤波值（时间常数 6 h），报警时按突变量一次修正"""
    def step(self, i, diff, noise, alarm, jump, model):
        self.b[0] += DT / 21600 * (model.resid[i % 15] - self.b[0])
        self.b[0][alarm] += jump[alarm]


class Car(NoFix):
    """按需校准：各分区采用一维卡尔曼滤波，P 为偏差估计的误差方差，超过阈值 th 时派车"""
    R, Q = 0.1, 0.9 / 720                                                # R 小车单次测量的噪声方差，Q 偏差每分钟的过程噪声方差，(%RH)²

    def __init__(self, shape, own, th=1.0, **kw):
        super().__init__(shape, own)
        S = shape[0]
        self.own, self.th = own, np.broadcast_to(np.asarray(th, float), (S,))[:, None]
        self.P, self.rung = np.full(shape, 4.0), np.zeros(shape, bool)   # rung：已报警、尚未完成现场测量的分区
        self.x, self.goal, self.done = np.zeros(S), np.full(S, -1), np.zeros(S, int)      # 位置 m，目标分区（-1 表示空闲），测量完成时刻

    # ---- 偏差估计 ----
    def wait(self, alarm):
        self.P += self.Q                                                 # 时间更新：无现场测量时误差方差逐步增大
        self.P[alarm] = 25.0

    def watch(self, i, model):
        """两次现场测量之间的量测更新，由子类实现，按需校准不使用"""

    def learn(self, k, z, m, model):
        """量测更新：第 k 次仿真的 z 区完成现场测量，m 为测得的偏差（湿度，CO2）"""
        K = self.P[k, z] / (self.P[k, z] + self.R)
        self.b[:, k, z] += K * (m - self.b[:, k, z])
        self.P[k, z] *= 1 - K

    def want(self):
        return self.P > self.th

    def pick(self, k, want):
        if self.P[k].max() > 5:                                          # 存在报警时优先前往报警分区
            return int(np.argmax(self.P[k]))
        c = np.nonzero(want)[0]                                          # 否则前往距离最近的待校准分区
        return int(c[np.argmin(np.abs(ZONE_X[c] - self.x[k]))])

    # ---- 小车调度 ----
    def step(self, i, diff, noise, alarm, jump, model):
        """diff：最近 3 min 固定传感器读数与现场真值之差；noise：小车的量测噪声；own：小车传感器的固定偏差"""
        self.wait(alarm)
        self.watch(i, model)
        self.rung |= alarm
        for k in np.nonzero((self.goal >= 0) & (self.done == i))[0]:     # 测量完成：与固定传感器同一时段的均值比较
            z = self.goal[k]
            self.learn(k, z, diff[:, :, k, z].mean(0) - self.own[k] - noise[:, k, z], model)
            self.goal[k], self.rung[k, z] = -1, False
        self.go(i)

    def go(self, i):
        if i <= 30:
            return
        idle, want = self.goal < 0, self.want()
        busy = want.any(1)
        for k in np.nonzero(idle & ~busy & (self.x != 0))[0]:            # 无任务时返回充电点
            self.dist[k] += self.x[k]
            self.x[k] = 0.0
        for k in np.nonzero(idle & busy)[0]:
            z = self.pick(k, want[k])
            d = abs(ZONE_X[z] - self.x[k])
            self.goal[k], self.x[k] = z, ZONE_X[z]
            self.done[k] = i + max(1, int(np.ceil(d / CAR_SPEED / 60))) + EXTRA_MIN + STOP_MIN
            self.dist[k] += d
            self.visits[k] += 1
            self.rings[k] += self.rung[k, z]


class RoundCar(Car):
    """定时校准：每隔 every_h 小时依次巡检 4 个分区"""
    def __init__(self, shape, own, every_h=12, **kw):
        super().__init__(shape, own)
        self.every, self.queue = int(every_h * 60), [[] for _ in range(shape[0])]

    def go(self, i):
        if i and i % self.every == 0:
            self.queue = [[0, 1, 2, 3] if x < 24 else [3, 2, 1, 0] for x in self.x]
        super().go(i)
        self.rings[:] = 0                                                # 按固定间隔派车，与报警无关

    def want(self):
        w = np.zeros(self.P.shape, bool)
        for k, q in enumerate(self.queue):
            if q:
                w[k, q[0]] = True
        return w

    def pick(self, k, want):
        return self.queue[k].pop(0)


class JointCar(Car):
    """联合校准（创新点）：利用传感器的日常读数和小车的现场测量，联合估计传感器偏差与温室模型系数，偏差估计误差的方差超过阈值时派车。

    各分区采用扩展卡尔曼滤波估计 4 个状态：湿度偏差 b 和 3 个模型系数，C 为误差协方差。量测方程：
        每 15 min：   读数 - 模型 = b + 灵敏度 * 系数误差 + 模型误差（方差不小于 RM）
        现场测量后：  m = b + 量测噪声（方差 R）
    固定传感器的日常读数用于校准模型，现场测量用于确定偏差。校准后的模型持续约束偏差估计，使 b 的方差增长减缓，从而减少派车次数。
    模型误差的方差由新息最近一天的波动估计，并扣除系数不确定性引起的部分。剩余部分按最不利情况处理：假设误差在一天内完全相关，
    96 个采样仅相当于 1 个独立样本，因此方差取 96 倍。模型严重失配时，模型信息的权重趋近于零，方法退化为 Car。
    CO2 无对应的模型信息，仍按 Car 的方法校正。QA、RM 和 th 在参数选取用的仿真（TUNE）上确定，不使用正式对比的仿真（FRESH）。
    现场测量与原估计之差超过标准差的 GATE 倍时，判定传感器状态已改变（例如已更换传感器），以本次测量为准。
    """
    QA, RM, SD = 0.005 ** 2 / DAY, 30.0, 0.15                            # 系数每分钟的过程噪声方差；模型误差方差的下限；系数初始误差的标准差
    GATE = 5.0

    def __init__(self, shape, own, th=1.2, **kw):
        super().__init__(shape, own, th)
        self.C = np.zeros((4, 4) + shape)
        self.C[0, 0] = 4.0
        for j in (1, 2, 3):
            self.C[j, j] = self.SD ** 2
        self.mean, self.var = np.zeros(shape), np.full(shape, 4.0)       # 新息最近一天的均值；扣除系数不确定性后的剩余方差

    def wait(self, alarm):
        self.P += self.Q                                                 # P 仅用于 CO2
        self.C[0, 0] += self.Q
        for j in (1, 2, 3):
            self.C[j, j] += self.QA
        self.C[0, 0][alarm] += 25.0

    def watch(self, i, model):
        if i % 15 != 14 or i <= 60:
            return
        C, ok = self.C, self.C[0, 0] <= 20                               # 报警后尚未完成现场校准的分区暂停更新
        e = model.resid.mean(0) - self.b[0]
        h = np.concatenate([np.ones((1,) + e.shape), 100 * model.S / model.sat])
        Ch = np.einsum('ij...,j...->i...', C, h)
        known = np.einsum('i...,ij...,j...->...', h[1:], C[1:, 1:], h[1:])           # 系数不确定性引起的新息方差
        d = (e - self.mean) * ok
        self.mean += d / 96
        self.var += (d ** 2 - known - self.var) * ok / 96
        K = Ch / ((h * Ch).sum(0) + np.maximum(self.RM, 96 * self.var)) * ok
        C -= K[:, None] * Ch[None]
        self.b[0] += K[0] * e
        model.shift((slice(None), slice(None)), K[1:] * e)

    def learn(self, k, z, m, model):
        e = m[0] - self.b[0, k, z]
        if e ** 2 > self.GATE ** 2 * (self.C[0, 0, k, z] + self.R):
            self.C[0, 0, k, z], self.P[k, z] = max(self.C[0, 0, k, z], 10.0), max(self.P[k, z], 10.0)
        c = self.C[:, 0, k, z].copy()
        K = c / (c[0] + self.R)
        self.C[:, :, k, z] -= np.outer(K, c)
        d = K * e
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
