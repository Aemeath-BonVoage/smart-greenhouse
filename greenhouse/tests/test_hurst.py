"""对照方法 hurst.py 的测试"""
import numpy as np
import pytest
from scipy.special import gamma, kv
from params import *
from car import Car
from hurst import HurstCar

ONE = np.zeros((1, 2))                                                   # 1 次仿真，小车自己的传感器没有偏差


# ---- 估计 ----
def kernel(s, t, nu, hours, amp, alarms):
    """论文式 (6) 的 Matern 核，用贝塞尔函数直接写；每次报警再加一个从那一刻起的常数偏差。s、t 单位是分钟"""
    r = np.sqrt(2 * nu) * np.maximum(np.abs(s[:, None] - t[None]), 1e-9) / (hours * 60)
    K = amp ** 2 * 2 ** (1 - nu) / gamma(nu) * r ** nu * kv(nu, r)
    return K + 25.0 * sum((s[:, None] >= a) & (t[None] >= a) for a in alarms)


def direct(t, y, now, *k):
    """论文式 (12)、(13)：解线性方程组，得到 now 时刻的预测值、方差；再加对数边际似然"""
    G, g = kernel(t, t, *k) + Car.R * np.eye(len(t)), kernel(t, now, *k)[:, 0]
    a = np.linalg.solve(G, y)
    return g @ a, kernel(now, now, *k)[0, 0] - g @ np.linalg.solve(G, g), -(y @ a + np.linalg.slogdet(G)[1]) / 2


@pytest.mark.parametrize('nu', [0.5, 1.5, 2.5])
def test_recursion_equals_direct_gp(nu):
    """随机的测量时刻、测量值、报警时刻，走 10 天：递推的预测值、方差、似然、选中的幅度，都和直接解方程组一样"""
    r, n, hours, amp = np.random.default_rng(int(10 * nu)), 10 * DAY, 60.0, (0.5, 2.0, 5.0)
    car = HurstCar((1, Z), ONE, nu=nu, hours=hours, amp=amp)
    when = [np.sort(r.choice(n, 25, replace=False)) for _ in range(Z)]
    value = [np.cumsum(r.normal(0, 1 + z, (25, 2)), 0) * [1, 25] for z in range(Z)]
    ring = [np.sort(r.choice(n, 2, replace=False)) for _ in range(Z)]
    look, chosen = set(r.choice(n, 60, replace=False)), set()
    for i in range(n):
        car.wait(np.array([[i in ring[z] for z in range(Z)]]))
        for z in range(Z):
            for j in np.nonzero(when[z] == i)[0]:
                car.learn(0, z, value[z][j], None)
        for z in range(Z) if i in look else ():
            past = when[z] <= i                                          # 只有过去的数据
            for q, unit in enumerate((1, 25)) if past.any() else ():
                alarms = [a for a in ring[z] if a <= i and q == 0]       # 报警只说明湿度传感器读偏
                D = [direct(when[z][past], value[z][past, q] / unit, np.array([i]), nu, hours, a, alarms) for a in amp]
                np.testing.assert_allclose(car.fit[q, :, 0, z], [d[2] for d in D], rtol=1e-6, atol=1e-6)
                best = int(np.argmax([d[2] for d in D]))
                chosen.add(best)
                assert abs(car.b[q, 0, z] / unit - D[best][0]) < 1e-6
                if q == 0:
                    assert abs(car.P[0, z] - D[best][1]) < 1e-6
    assert chosen == {0, 1, 2}                                           # 三个候选幅度都选到过，才算都对过


# ---- 派车 ----
def drive(car, bias, ring=None):
    """不接大棚，只喂读偏，形状 (分钟数, 4)。model 传 None：估计和派车要是用了大棚模型，这里就会报错。返回每分钟的 (估计, 要去的区)"""
    out = []
    for i, b in enumerate(bias):
        diff = np.zeros((3, 2, 1, Z))
        diff[:, 0, 0] = b
        car.step(i, diff, np.zeros((2, 1, Z)), np.array([[ring == (i, z) for z in range(Z)]]), None, None)
        out.append((car.b[0, 0].copy(), car.goal[0]))
    return out


def test_budget():
    """总频率固定为 4 / th：th 越大，次数越少"""
    for th in (12.0, 48.0):
        car = HurstCar((1, Z), ONE, th=th)
        drive(car, np.zeros((6 * DAY, Z)))
        assert np.isclose(car.f.sum(), Z / th)
        assert abs(car.visits[0] - Z * (1 + 144 / th)) <= Z              # 一开始每区一次，以后每 th 小时一次


def test_more_visits_where_less_certain():
    """一个区漂得厉害，另外三个不漂：漂得厉害的那个似然选出的幅度大，更没把握，分到的次数最多"""
    bias = np.zeros((10 * DAY, Z))
    bias[:, 2] = 10 * np.sin(np.arange(10 * DAY) / DAY * 2)
    car = HurstCar((1, Z), ONE, th=24.0)
    drive(car, bias)
    assert car.fit[0, :, 0, 2].argmax() == 2 and car.n[0, 2] >= np.delete(car.n[0], 2).max() + 2      # 多 1 次可能只是凑整


def test_alarm_same_as_car():
    """突然读偏并报警：和 Car 同一分钟出发去同一个区，同一分钟改正"""
    bias = np.zeros((2500, Z))
    bias[2000:, 2] = 5
    a, b = (drive(c, bias, ring=(2003, 2)) for c in (Car((1, Z), ONE, th=2.5), HurstCar((1, Z), ONE, th=60.0)))
    fixed = [next(i for i, (e, _) in enumerate(x) if e[2] > 4) for x in (a, b)]
    assert a[2002][1] == b[2002][1] == -1 and a[2003][1] == b[2003][1] == 2          # 之前都闲着，报警那一分钟都去 2 号区
    assert fixed[0] == fixed[1] < 2015
    assert abs(b[-1][0][2] - 5) < 0.5
