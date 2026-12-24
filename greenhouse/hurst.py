"""对照方法：Hurst 等人的“高斯过程修正漂移 + 按不确定程度安排校准”，搬到大棚的小车上。

论文：Hurst 等，Not all those who drift are lost: Drift correction and calibration scheduling for the IoT，
      IEEE Internet of Things Journal，2026，13(2)：2144-2154，doi 10.1109/JIOT.2025.3628204。这里照 arXiv 2506.09186 第 1 版写，期刊版可能有改动
用法：python hurst.py  选参数，后面可以跟 KERNELS 里的名字。正式对比在 experiments.py 里，和其他办法一起跑

和论文的对应
    论文 4.1 节：传感器的每个系数建一个随时间变化的高斯过程，只用历次校准和校准误差来训练。
        这里：每区的湿度读偏、CO2 读偏各建一个，只用小车历次测量来训练，两次测量之间用预测值修正读数。
        按论文的“在线”设定，只用过去的数据。估计和派车都不用大棚模型，这是它和 JointCar 的区别；
        突然读偏的报警是几种办法共用的，来自大棚模型，论文里没有。
    论文 2.2 节：核的幅度取边际似然最大的。这里：一样，逐区选，每测一次重选一回。
        长度，论文 2.2 节说也这样选，5.2 节实际是比较几个固定值，取 200 h。这里照 5.2 节；试过也用似然选，数据太少，更差。
    论文 4.2 节算法 1：总校准频率固定为 传感器数 / T0，按不确定程度分给各个传感器，每小时更新一次，间隔不超过 T_max。
        这里：一样，阈值 th 就是 T0（小时）。th 越大，总次数越少；哪个区更没把握，就多分给它几次。

改了论文的哪些地方，为什么
    1 论文每次直接解方程组。这里每分钟都要估计，太慢，改用卡尔曼递推。一维 Matern 核的高斯过程和线性状态空间模型
      严格等价，结果一样，tests/test_hurst.py 里逐点对过。
    2 论文的不确定程度用相对误差（标准差 / 系数）。读偏会过零，相对误差会变成无穷大；4 个区单位又相同，所以直接用标准差。
      论文对一个传感器的所有系数求均方根，这里只看湿度；把 CO2 也算进去试过，没有差别。
    3 论文假定漂移是平滑的，没管突然读偏。这里一报警就加一个“从此刻起的常数偏差”，方差 25，并马上去测，都和 Car 一样。
      以前的测量不扔，漂移的趋势还能接着用。报警多出来的测量不占 4 / th 的预算，但照样算进出车次数。
    4 论文没给的数：光滑度，先取常用的 1.5；T_max，取 3 倍 T0。

选参数
    准则（跑之前写定）：TUNE 的 24 次仿真、原来的设定，取每天测 2、4、8 次时湿度误差的平均，最小的入选；差别不到 0.003 就选离论文近的。
    取值办法改过一次：原定在几个 th 之间线性插值，看到换一批 th 结果会有 0.005～0.01 的起伏，在选定之前改成 8 个 th 拟合二次曲线，候选都一样处理。
    先用只算读偏和小车、不算大棚的快速版本扫了 48 组（光滑度 3 个、长度 4 个、幅度下限 4 个），再用完整仿真复核最好的一组和它的邻居：
        选中的 0.399；幅度下限 0.5、1、4 是 0.416、0.410、0.406，光滑度 0.5、2.5 是 0.458、0.414，长度 100、400 h 是 0.438、0.419
        同样算法下 Car 是 0.406
    选参数用的是改进大棚模型和小车噪声以前的版本。那两处改动对各种办法一样，这里没有重选。
    论文认为最好的长度 200 h 在这里也最好，只有幅度的下限提到了 2 %RH：刚开始测得少，最大似然容易把幅度估得太小。
"""
import sys
import time
from multiprocessing import Pool
import numpy as np
from scipy.linalg import expm, solve_continuous_lyapunov
from params import *
from car import Car


def matern(nu, hours):
    """幅度为 1 的 Matern 核写成状态空间模型，nu 取 0.5、1.5、2.5。返回一分钟的转移矩阵、稳态协方差"""
    n = round(nu + 0.5)
    F = np.eye(n, k=1)                                                   # 状态：函数值和它的各阶导数，时间以 长度 / sqrt(2 nu) 为单位
    F[-1] = -np.poly(-np.ones(n))[:0:-1]                                 # 特征多项式 (s + 1)^n
    V = solve_continuous_lyapunov(F, -np.diag(np.eye(n)[-1]))
    return expm(F * np.sqrt(2 * nu) / (hours * 60)), V / V[0, 0]


class HurstCar(Car):
    """th：论文的 T0，平均每个区隔多少小时去一次。nu、hours、amp：核的光滑度、长度，幅度的几个候选值 %RH"""
    ALPHA, LONGEST = 0.1, 3.0                                            # 新频率占的权重，论文里 0.1 最好；T_max 是 T0 的几倍
    UNIT = np.array([1.0, 25.0])                                         # CO2 读偏除以 25 ppm，就和湿度用同一套参数，Car 也是共用一套

    def __init__(self, shape, own, th=24.0, nu=1.5, hours=200.0, amp=(2.0, 4.0, 8.0), **kw):
        super().__init__(shape, own, th)
        A, V = matern(nu, hours)
        n, full = len(A), (2, len(amp)) + shape
        self.A, V1 = np.eye(n + 1), np.zeros((n + 1, n + 1))             # 最后多一个状态：突然读偏留下的常数偏差，平时是 0
        self.A[:n, :n], V1[:n, :n] = A, V
        grow = lambda M: M[..., None, None, None, None] * np.square(amp)[:, None, None]
        self.m, self.C = np.zeros((n + 1,) + full), grow(V1) * np.ones(full)         # 每个候选幅度的均值、协方差
        self.W = grow(V1 - self.A @ V1 @ self.A.T)                       # 一分钟里新增的协方差
        self.fit = np.zeros(full)                                        # 对数边际似然
        self.n, self.age, self.f = np.zeros(shape), np.full(shape, np.inf), np.ones(shape) / self.th     # 测过几次，隔了几小时，每小时几次
        self.estimate()

    # ---- 估计 ----
    def estimate(self):
        """每区挑似然最大的幅度，用它的预测值和方差"""
        best = self.fit.argmax(1)[:, None]
        choose = lambda a: np.take_along_axis(a, best, 1)[:, 0]
        self.b = choose(self.m[0] + self.m[-1]) * self.UNIT[:, None, None]
        self.P = choose(self.C[0, 0] + 2 * self.C[0, -1] + self.C[-1, -1])[0]

    def wait(self, alarm):
        self.m = np.tensordot(self.A, self.m, 1)
        self.C = np.tensordot(self.A, np.tensordot(self.A, self.C, 1).swapaxes(0, 1), 1) + self.W
        self.C[-1, -1, 0][:, alarm] += 25.0
        self.age += 1 / 60
        self.age[alarm] = np.inf
        self.estimate()

    def learn(self, k, z, m, model):
        C = self.C[..., k, z]
        c = C[:, 0] + C[:, -1]                                           # 各个状态和读偏（平滑部分 + 常数偏差）的协方差
        s = c[0] + c[-1] + self.R
        e = (m / self.UNIT)[:, None] - self.m[0, ..., k, z] - self.m[-1, ..., k, z]
        self.m[..., k, z] += c / s * e
        C -= c[:, None] * c / s
        self.fit[..., k, z] -= (e * e / s + np.log(s)) / 2
        self.n[k, z] += 1
        self.age[k, z] = 0
        self.estimate()

    # ---- 派车 ----
    def go(self, i):
        if i % 60 == 0:                                                  # 论文的算法 1
            u = np.sqrt(self.P) / np.maximum(self.n, 1) ** 2             # 除以次数的平方，免得次数都压到一个区
            low = 1 / (self.LONGEST * self.th)
            f = low + Z * (1 / self.th - low) * u / u.sum(1, keepdims=True)
            self.f += self.ALPHA * (f - self.f)
        super().go(i)

    def want(self):
        return self.age * self.f > 1

    def pick(self, k, want):
        new = np.isinf(self.age[k])
        if new.any():                                                    # 有报警，先去报警的区
            return int(np.argmax(np.where(new, self.P[k], 0)))
        c = np.nonzero(want)[0]                                          # 其余挑最近的
        return int(c[np.argmin(np.abs(ZONE_X[c] - self.x[k]))])


# ---- 选参数 ----
TUNE_TH = [64, 50, 38, 29, 22, 17, 13.5, 11]
KERNELS = {'选中的': {}, '幅度下限 0.5': dict(amp=(0.5, 1, 2, 4, 8)), '幅度下限 1': dict(amp=(1, 2, 4, 8)), '幅度下限 4': dict(amp=(4, 8)),
           '光滑度 0.5': dict(nu=0.5), '光滑度 2.5': dict(nu=2.5), '长度 100 h': dict(hours=100), '长度 400 h': dict(hours=400)}


def job(a):
    from experiments import TUNE                                         # experiments 也要用这个文件，所以到用的时候才导入
    from sim import run
    kernel, ths = a
    n = len(TUNE)
    r = run(list(TUNE) * len(ths), fix=HurstCar, car_kw=dict(KERNELS[kernel], th=np.repeat(ths, n)))
    return [{k: np.mean(r[k][j * n:(j + 1) * n]) for k in ('visits', 'err', 'over')} for j in range(len(ths))]


def tune(names):
    """按文件开头的准则比较几组核参数。曲线用 log(次数) 的二次函数拟合，压掉随机起伏"""
    n = len(TUNE_TH)
    with Pool(3) as p:
        rows = sum(p.imap(job, [(k, TUNE_TH[j:j + 2]) for k in names for j in range(0, n, 2)]), [])
    for j, name in enumerate(names):
        part = rows[j * n:(j + 1) * n]
        v = np.log([r['visits'] for r in part])
        a = {k: np.polyval(np.polyfit(v, [r[k] for r in part], 2), np.log([2, 4, 8])) for k in ('err', 'over')}
        print(f"{name}：每天测 2、4、8 次时，湿度误差 {a['err'].round(3)}，平均 {a['err'].mean():.4f}；超限 {a['over'].round(2)}%")


if __name__ == '__main__':
    t = time.time()
    tune(sys.argv[1:] or list(KERNELS))
    print(f'用时 {time.time() - t:.0f} s')
