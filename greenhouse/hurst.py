"""对照方法：Hurst 等人提出的高斯过程漂移校正与基于不确定度的校准调度，移植到温室巡检小车。

文献：Hurst 等，Not all those who drift are lost: Drift correction and calibration scheduling for the IoT，
      IEEE Internet of Things Journal，2026，13(2)：2144-2154，doi 10.1109/JIOT.2025.3628204。实现依据 arXiv 2506.09186 第 1 版，期刊版可能有改动
用法：python hurst.py  选取核参数，可附加 KERNELS 中的名称。正式对比由 experiments.py 与其他方法一并运行

与原文的对应关系
    4.1 节：为传感器的每个校准系数建立随时间变化的高斯过程，仅用历次校准及其误差训练。
        本实现：为各分区的湿度偏差、CO2 偏差分别建立高斯过程，仅用小车的历次测量训练，两次测量之间以预测值校正读数。
        采用原文的在线设定，只使用历史数据。估计与派车均不使用温室模型，这是与 JointCar 的区别；
        偏差突变报警由各方法共用，来自温室模型，原文无此项。
    2.2 节：核的幅度按边际似然最大选取。本实现相同，各分区独立选取，每次测量后重新选取。
        长度尺度在原文 2.2 节中同样按似然选取，5.2 节实际比较若干固定值后取 200 h。本实现依照 5.2 节；按似然选取经试验因数据过少而效果更差。
    4.2 节算法 1：总校准频率固定为 传感器数 / T0，按不确定度分配给各传感器，每小时更新一次，间隔不超过 T_max。
        本实现相同，阈值 th 即 T0（h）。th 越大，总次数越少；不确定度越大的分区，分配的次数越多。

与原文的差异及原因
    1 原文每次直接求解线性方程组。本实现每分钟更新一次估计，直接求解计算量过大，改用卡尔曼递推。一维 Matérn 核的高斯过程与
      线性状态空间模型严格等价，tests/test_hurst.py 对两者的结果作逐点比较。
    2 原文以相对误差（标准差 / 系数）衡量不确定度。偏差会过零，相对误差趋于无穷；4 个分区的单位又相同，因此直接采用标准差。
      原文对同一传感器的全部系数求均方根，本实现仅考虑湿度；计入 CO2 经试验无差别。
    3 原文假定漂移平滑，未考虑偏差突变。本实现在报警时叠加一个自该时刻起的常值偏差，方差为 25，并立即派车，与 Car 一致。
      历史测量予以保留，漂移趋势继续有效。报警引起的附加测量不占用 4 / th 的预算，但计入派车次数。
    4 原文未给出的参数：光滑度取常用值 1.5；T_max 取 3 倍 T0。

参数选取
    准则（运行前确定）：在 TUNE 的 24 次标称工况仿真上，取日均校准 2、4、8 次时湿度偏差估计误差的平均值，最小者入选；差别小于 0.003 时取更接近原文者。
    求值方法修改过一次：原定在若干 th 之间线性插值，发现更换 th 会引起 0.005～0.01 的波动后，在确定参数之前改为对 8 个 th 拟合二次曲线，各候选参数处理方式相同。
    先用仅含偏差与小车的简化仿真扫描 48 组参数（光滑度 3 个、长度尺度 4 个、幅度下限 4 个），再用完整仿真复核最佳的一组及其相邻组，误差（%RH）如下：
        入选参数 0.399；幅度下限取 0.5、1、4 时为 0.416、0.410、0.406，光滑度取 0.5、2.5 时为 0.458、0.414，长度尺度取 100、400 h 时为 0.438、0.419
        按相同方法计算，Car 为 0.406
    参数选取先于温室模型和小车噪声的改进。两处改动对各方法同样适用，未重新选取。
    原文认为最佳的长度尺度 200 h 在此同样最佳，仅将幅度下限提高至 2 %RH：初期测量较少，最大似然容易低估幅度。
"""
import sys
import time
from multiprocessing import Pool
import numpy as np
from scipy.linalg import expm, solve_continuous_lyapunov
from params import *
from car import Car


def matern(nu, hours):
    """单位幅度 Matérn 核的状态空间形式，nu 取 0.5、1.5、2.5。返回 1 min 的状态转移矩阵和稳态协方差"""
    n = round(nu + 0.5)
    F = np.eye(n, k=1)                                                   # 状态为函数值及其各阶导数，时间以 长度尺度 / sqrt(2 nu) 为单位
    F[-1] = -np.poly(-np.ones(n))[:0:-1]                                 # 特征多项式 (s + 1)^n
    V = solve_continuous_lyapunov(F, -np.diag(np.eye(n)[-1]))
    return expm(F * np.sqrt(2 * nu) / (hours * 60)), V / V[0, 0]


class HurstCar(Car):
    """th：原文的 T0，各分区的平均校准间隔 h。nu、hours、amp：核的光滑度、长度尺度 h、幅度候选值 %RH"""
    ALPHA, LONGEST = 0.1, 3.0                                            # 新频率的权重，原文以 0.1 为最佳；T_max 与 T0 之比
    UNIT = np.array([1.0, 25.0])                                         # CO2 偏差除以 25 ppm 后与湿度共用一组参数，Car 同样共用

    def __init__(self, shape, own, th=24.0, nu=1.5, hours=200.0, amp=(2.0, 4.0, 8.0), **kw):
        super().__init__(shape, own, th)
        A, V = matern(nu, hours)
        n, full = len(A), (2, len(amp)) + shape
        self.A, V1 = np.eye(n + 1), np.zeros((n + 1, n + 1))             # 末位的附加状态为偏差突变产生的常值偏差，无突变时为 0
        self.A[:n, :n], V1[:n, :n] = A, V
        grow = lambda M: M[..., None, None, None, None] * np.square(amp)[:, None, None]
        self.m, self.C = np.zeros((n + 1,) + full), grow(V1) * np.ones(full)         # 各候选幅度的均值、协方差
        self.W = grow(V1 - self.A @ V1 @ self.A.T)                       # 每分钟的过程噪声协方差
        self.fit = np.zeros(full)                                        # 对数边际似然
        self.n, self.age, self.f = np.zeros(shape), np.full(shape, np.inf), np.ones(shape) / self.th     # 测量次数，距上次测量的时间 h，校准频率 1/h
        self.estimate()

    # ---- 偏差估计 ----
    def estimate(self):
        """各分区选取似然最大的幅度，采用其预测值和方差"""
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
        c = C[:, 0] + C[:, -1]                                           # 各状态与总偏差（平滑部分 + 常值偏差）的协方差
        s = c[0] + c[-1] + self.R
        e = (m / self.UNIT)[:, None] - self.m[0, ..., k, z] - self.m[-1, ..., k, z]
        self.m[..., k, z] += c / s * e
        C -= c[:, None] * c / s
        self.fit[..., k, z] -= (e * e / s + np.log(s)) / 2
        self.n[k, z] += 1
        self.age[k, z] = 0
        self.estimate()

    # ---- 校准调度 ----
    def go(self, i):
        if i % 60 == 0:                                                  # 原文的算法 1
            u = np.sqrt(self.P) / np.maximum(self.n, 1) ** 2             # 除以测量次数的平方，避免校准集中于单个分区
            low = 1 / (self.LONGEST * self.th)
            f = low + Z * (1 / self.th - low) * u / u.sum(1, keepdims=True)
            self.f += self.ALPHA * (f - self.f)
        super().go(i)

    def want(self):
        return self.age * self.f > 1

    def pick(self, k, want):
        new = np.isinf(self.age[k])
        if new.any():                                                    # 存在报警时优先前往报警分区
            return int(np.argmax(np.where(new, self.P[k], 0)))
        c = np.nonzero(want)[0]                                          # 否则前往距离最近的待校准分区
        return int(c[np.argmin(np.abs(ZONE_X[c] - self.x[k]))])


# ---- 参数选取 ----
TUNE_TH = [64, 50, 38, 29, 22, 17, 13.5, 11]
KERNELS = {'选定核': {}, '幅度下限 0.5': dict(amp=(0.5, 1, 2, 4, 8)), '幅度下限 1': dict(amp=(1, 2, 4, 8)), '幅度下限 4': dict(amp=(4, 8)),
           '光滑度 0.5': dict(nu=0.5), '光滑度 2.5': dict(nu=2.5), '长度 100 h': dict(hours=100), '长度 400 h': dict(hours=400)}


def job(a):
    from experiments import TUNE                                         # experiments 也导入本模块，为避免循环导入而在此处导入
    from sim import run
    kernel, ths = a
    n = len(TUNE)
    r = run(list(TUNE) * len(ths), fix=HurstCar, car_kw=dict(KERNELS[kernel], th=np.repeat(ths, n)))
    return [{k: np.mean(r[k][j * n:(j + 1) * n]) for k in ('visits', 'err', 'over')} for j in range(len(ths))]


def tune(names):
    """按模块说明中的准则比较各组核参数。以 log(次数) 的二次函数拟合曲线，抑制随机波动"""
    n = len(TUNE_TH)
    with Pool(3) as p:
        rows = sum(p.imap(job, [(k, TUNE_TH[j:j + 2]) for k in names for j in range(0, n, 2)]), [])
    for j, name in enumerate(names):
        part = rows[j * n:(j + 1) * n]
        v = np.log([r['visits'] for r in part])
        a = {k: np.polyval(np.polyfit(v, [r[k] for r in part], 2), np.log([2, 4, 8])) for k in ('err', 'over')}
        print(f"{name}：日均校准 2、4、8 次时，湿度偏差估计误差 {a['err'].round(3)}，平均 {a['err'].mean():.4f}；超限 {a['over'].round(2)}%")


if __name__ == '__main__':
    t = time.time()
    tune(sys.argv[1:] or list(KERNELS))
    print(f'用时 {time.time() - t:.0f} s')
