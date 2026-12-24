"""模型预测控制的测试。运行：python -m pytest tests/test_mpc.py -q"""
import numpy as np
import pytest
from scipy.optimize import minimize
import mpc
from params import *
from house import House, hs
from mpc import MPC, N, M, FLOOR, forecast, model, solve
from sim import run


pytestmark = pytest.mark.filterwarnings('ignore:Values in x')               # scipy 的 SLSQP 迭代中会短暂越界再返回，不影响结果
SAME = [300, 300]                                    # 同一种子运行两次，仅湿度权重不同：第一次约束较严，第二次较松


@pytest.fixture(scope='module')
def loop():
    """闭环仿真 3 天，记录每次求解的问题和预测的补光状态"""
    asked, lamps = [], {}

    def spy(c, A, e, floor, lo, x):
        asked.append((c, A, e, lo, x))
        return solve(c, A, e, floor, lo, x)

    class Spy(MPC):
        def ahead(self, i, *a):
            sky = super().ahead(i, *a)
            lamps[i] = sky[1]
            return sky
    with pytest.MonkeyPatch.context() as m:
        m.setattr(mpc, 'solve', spy)
        r = run(SAME, days=3, skip=1, faults=False, keep=True, control=Spy, future=forecast(SAME, 3), wet=[0.1, 0.0062])
    return r, asked, lamps


def gaps(c, A, e, lo, x):
    """一批问题的目标值相对 scipy 通用优化器的差值。采用 SLSQP，因为 L-BFGS-B 对此类分段目标偶尔提前终止"""
    out = []
    for c, A, e, lo, x in zip(c, A, e, lo, x):
        def f(v):
            r = np.maximum(FLOOR, A @ v + e)
            return c @ v + r @ r, c + 2 * A.T @ r
        best = minimize(f, np.full(len(c), 0.5), jac=True, method='SLSQP', bounds=[(l, 1) for l in lo], options=dict(maxiter=2000, ftol=1e-13)).fun
        out.append((f(x)[0] - best) / max(1, abs(best)))
    return np.array(out)


def test_solver_on_made_up_problems():
    g = np.random.default_rng(0)
    c, A, e, lo = g.normal(size=(8, 2 * N)), g.normal(size=(8, 4 * N, 2 * N)), 3 * g.normal(size=(8, 4 * N)), g.uniform(0, 0.4, (8, 2 * N))
    assert np.abs(gaps(c, A, e, lo, solve(c, A, e, FLOOR, lo, lo))).max() < 1e-3


def test_solver_on_real_problems(loop):
    """从仿真中随机抽取 100 个实际求解的问题"""
    g, asked = np.random.default_rng(1), loop[1]
    picked = [[v[s, z] for v in asked[i]] for i, s, z in zip(g.integers(20, len(asked), 100), g.integers(2, size=100), g.integers(Z, size=100))]
    c, A, e, lo, x = (np.stack(v) for v in zip(*picked))
    assert np.abs(gaps(c, A, e, lo, solve(c, A, e, FLOOR, lo, x))).max() < 1e-3


def drive(house, minutes, G=100.0, To=5.0, **u):
    """在恒定的气象和开度下推进被控对象"""
    u = {k: np.full((1, Z), u.get(k, 0.0)) for k in ('heat', 'fan', 'window', 'co2', 'mist', 'shade', 'lamp', 'drip')}
    for _ in range(minutes):
        house.advance(u, G, To, 0.8 * hs(To), 0, 0)


@pytest.mark.parametrize('dt,near_T,near_RH', [(60, 0.05, 0.2), (300, 0.15, 0.5)])
def test_model_is_the_nominal_house(dt, near_T, near_RH):
    """被控对象取标称参数时，模型与其一致。观测器的步长为 1 min，预测的步长为 5 min"""
    h, zero = House((1, Z), F_EV, F_U, 1.0), np.zeros((1, Z))
    T, H = h.T, h.H
    for _ in range(3600 * 3 // dt):
        drive(h, dt // 60, heat=0.5, fan=0.3, lamp=1.0)
        T, H = model(dt, T, H, zero, zero, 0.5, 0.3, 0.0, 0.0, 100.0, 1.0, 5.0, 0.8 * hs(5.0))[:2]
        assert np.abs(T - h.T).max() < near_T and np.abs(100 * H / hs(T) - 100 * h.H / hs(h.T)).max() < near_RH


def test_gradients(monkeypatch):
    """预测对开度的导数与有限差分结果一致。求解时 4 个分区相互独立，因此测试中同样去除分区间的耦合"""
    monkeypatch.setattr(mpc, 'NEXT', np.zeros((Z, Z)))
    monkeypatch.setattr(mpc, 'SIDES', np.zeros(Z))
    c, x = MPC((1, Z)), np.random.default_rng(2).uniform(0.2, 0.6, (1, Z, 2 * N))
    c.T, c.H = np.full((1, Z), 17.0), 0.8 * hs(np.full((1, Z), 17.0))
    sky = c.ahead(600, np.full((1, Z), 100.0), np.full((1, 1), 5.0), np.full((1, 1), 0.8 * hs(5.0)))
    grads = c.predict(x, 0.0, sky)[2:]
    for j in range(2 * N):
        up, down = x.copy(), x.copy()
        up[..., j] += 1e-3
        down[..., j] -= 1e-3
        for g, a, b in zip(grads, c.predict(up, 0.0, sky), c.predict(down, 0.0, sky)):
            np.testing.assert_allclose(g[..., j], (a - b) / 2e-3, atol=0.03 * np.abs(g[..., j]).max())


def test_observer_removes_the_offset():
    """被控对象与模型严重失配、开度不变时，观测器收敛后的 1 h 预测应准确，不使用观测器则误差较大"""
    h, c = House((1, Z), 0.7 * F_EV, 1.2 * F_U, 1.3), MPC((1, Z))
    sun, To, Ho = np.full((1, Z), 100.0), np.full((1, 1), 5.0), np.full((1, 1), 0.8 * hs(5.0))
    x = np.repeat([0.4, 0.3], N) * np.ones((1, Z, 1))
    for i in range(300):
        c.watch(h.T, 100 * h.H / hs(h.T))
        c.past = 0.4, 0.3, 0.0, 0.0, sun, 0.0, To, Ho
        drive(h, 1, heat=0.4, fan=0.3)
    c.watch(h.T, 100 * h.H / hs(h.T))
    sky = c.ahead(600, sun, To, Ho)
    T, RH = c.predict(x, 0.0, sky)[:2]
    c.qd, c.md = np.zeros((2, 1, Z))
    T0, RH0 = c.predict(x, 0.0, sky)[:2]
    drive(h, N * M, heat=0.4, fan=0.3)
    err = lambda T, RH: (np.abs(T[..., -1] - h.T).max(), np.abs(RH[..., -1] - 100 * h.H / hs(h.T)).max())
    assert err(T, RH)[0] < 0.1 and err(T, RH)[1] < 0.3
    assert err(T0, RH0)[0] > 0.5 and err(T0, RH0)[1] > 3


def test_forecast_is_the_real_weather(loop):
    out = loop[0]['out']
    for ours, k in zip(forecast(SAME, 3), ('To', 'Ho', 'G')):
        np.testing.assert_array_equal(ours, out[k])


def test_lamp_is_foreseen(loop):
    """补光灯的关闭时刻，提前 1 h 的预测与实际一致。不计气温接近 25 ℃ 的时段：读数噪声会引起补光灯启停，无法预测"""
    r, _, lamps = loop
    real, T, seen = r['log']['lamp'], r['log']['T'], 0
    for i, lamp in lamps.items():
        if i % DAY >= 15 * 60 and i + N * M <= len(real) and T[i:i + N * M].max() < 24.5:
            np.testing.assert_allclose(lamp, real[i:i + N * M].reshape(N, M, 2, Z).mean(1), atol=1e-6, err_msg=str(i))
            seen += 0 < lamp.mean() < 1
    assert seen > 10


def test_loop(loop):
    """闭环仿真：开度在 0～1 之间，温度不低于下限；湿度约束较严时几乎不超限，放宽后加热能耗降低"""
    r = loop[0]
    for k in ('heat', 'fan'):
        assert 0 <= r['log'][k].min() and r['log'][k].max() <= 1
    assert r['cold'].max() < 0.1 and r['over'][0] < 0.05
    assert r['heat'][1] < 0.99 * r['heat'][0]
