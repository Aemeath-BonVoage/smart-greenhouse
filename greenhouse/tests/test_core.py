"""核心模块的测试。运行：python -m pytest tests -q"""
import json
from pathlib import Path
import numpy as np
import pytest
import conftest                                                          # 直接运行本文件时，由其将上级目录加入模块搜索路径
from params import *
from house import hs, climate
from controller import Controller, PI, tune_pi
from car import Model, JointCar
from sim import run

FILE = Path(__file__).parent / 'golden.json'
GOLD = json.loads(FILE.read_text(encoding='utf-8'))


@pytest.mark.parametrize('name', list(GOLD))
def test_same_as_saved(name):
    """回归测试：仿真结果与已保存的基准一致，防止改动代码时意外改变结果。有意改动后运行 python tests/test_core.py 重新生成基准"""
    g = GOLD[name]
    r = run(range(*g['seeds']), **g['args'])
    for k, v in g['result'].items():
        np.testing.assert_allclose(r[k], np.array(v, float), rtol=2e-4, atol=1e-6, err_msg=k)


def test_simc():
    t = tune_pi()
    assert np.allclose(t['温度'], (28.97, 3960, 0.2071, 2640), rtol=1e-3)
    assert np.allclose(t['湿度'], (56.97, 900, 0.0239, 900), rtol=2e-3)
    assert abs(t['相对增益'] - 0.8835) < 1e-3


def test_exchange_between_zones_conserves():
    """相邻分区间的换热与换气满足守恒：去除与室外的交换和设备作用后，4 个分区的变化率之和应为 0"""
    T, X = np.array([[14.0, 18, 22, 16]]), np.full((1, 4), CO2_OUT)
    H = np.array([[0.008, 0.012, 0.010, 0.009]])
    off = dict(heat=0, lamp=0, mist=0, vent=0, shade=0, co2=0)
    zero = np.zeros(4)
    a = climate(T, H, X, off, 0, T, H, f_ev=zero, f_u=zero, f_leak=zero)
    assert abs(a[0].sum()) < 1e-12 and abs(a[1].sum()) < 1e-15
    assert np.abs(a[0]).max() > 0


def test_pi_does_not_wind_up():
    """抗积分饱和：输出饱和时停止积分，误差变号后输出应立即离开上限"""
    p = PI(0.2, 2640, (1,))
    for _ in range(2000):
        p.step(np.array([10.0]))
    assert p.step(np.array([-1.0]))[0] < 1


def drive(k=None, n=600):
    """以时变输入驱动模型。k 为系数，形状 (3, 1, 4)"""
    model = Model(np.full((1, 4), 0.01))
    if k is not None:
        model.k = k
    for i in range(n):
        T = 16 + 3 * np.sin(i / 200) + np.array([[0, 0.5, -0.3, 0.2]])
        u = dict(fan=np.full((1, 4), 0.3 + 0.2 * np.sin(i / 90)), window=0, mist=0, shade=0, lamp=0)
        model.advance(T, u, max(0, 300 * np.sin(i / 200)), 0.7 * hs(6.0))
        model.sat = hs(T)
    return model


@pytest.mark.parametrize('j', range(3), ids=['蒸腾', '通风', '光照调制'])
def test_model_sensitivity(j):
    """单独改变一个分区的一个系数并重新计算，差分结果与该分区的灵敏度一致。灵敏度未计入相邻分区的耦合，允许 10 % 的误差"""
    base, d = drive(), 1e-4
    for z in range(4):
        H = []
        for s in (d, -d):
            k = Model(base.H).k
            k[j, 0, z] += s
            H.append(drive(k).H[0, z])
        assert base.S[j, 0, z] == pytest.approx((H[0] - H[1]) / (2 * d), rel=0.1)


def test_shift_is_like_starting_over():
    """系数修正后同步修正的水汽浓度，与一开始即采用新系数的结果接近"""
    d = np.zeros((3, 1, 4))
    d[:, 0, 1] = 0.02, -0.02, 0.02
    a, b = drive(), drive(Model(np.zeros((1, 4))).k + d)
    was = a.H.copy()
    a.shift((slice(None), slice(None)), d)
    assert abs(b.H - was)[0, 1] > 1e-5
    np.testing.assert_allclose((a.H - was)[0, 1], (b.H - was)[0, 1], rtol=0.15)


def test_bad_model_falls_back_to_plain_visits():
    """模型完全失配（残差大幅随机波动）时，滤波器自动降低模型权重：阈值相同时，派车次数和误差与 Car 相当"""
    class Wild(JointCar):
        noise = np.random.default_rng(0)

        def watch(self, i, model):
            if i % 60 == 0:
                self.wild = 15 * self.noise.standard_normal(self.P.shape)
            model.resid += self.wild
            super().watch(i, model)
            model.resid -= self.wild
    kw = dict(days=8, car_kw=dict(th=2.0))
    a, b = run(range(1, 9), fix=Wild, **kw), run(range(1, 9), fix='need', **kw)
    assert a['visits'].mean() < 1.1 * b['visits'].mean() and a['err'].mean() < 1.1 * b['err'].mean()


def test_alarm_limit_follows_the_noise():
    """日常波动较大时报警阈值自动提高，不产生误报；日常波动较小时，4 %RH 的突变应触发报警"""
    calm, wild = Model(np.full((1, 4), 0.01)), Model(np.full((1, 4), 0.01))
    g, T, rings = np.random.default_rng(0), np.full((1, 4), 16.0), [0, 0]
    base = 100 * 0.01 / hs(16.0)
    for i in range(3000):
        slow = 6 * np.sin(i / 7 + np.arange(4))
        for j, (m, y) in enumerate(((calm, 0), (wild, slow))):
            rings[j] += m.compare(i, base + y + 0.5 * g.standard_normal((1, 4)), T)[0].sum() * (i > 300)
    assert rings == [0, 0] and (wild.usual > 9 * calm.usual).all()
    hit = [calm.compare(3000 + i, base + 4 + 0.5 * g.standard_normal((1, 4)), T)[0] for i in range(6)]
    assert np.any(hit, axis=0).all()


def test_fan_opens_early_when_lamp_goes_off():
    """补光灯关闭、气温下降时，计入温度变化率的风机前馈应更大；温度稳定时两者相同"""
    T, RH, z, To = np.full((1, 4), 16.1), np.full((1, 4), 84.0), np.zeros((1, 4)), np.full((1, 1), 5.0)

    def fan(ramp, heat):
        c = Controller((1, 4), ramp=ramp)
        c.last = np.full((1, 4), heat), np.full((1, 4), 0.2)
        return c.climate_loop(0, T, RH, z, z, z, To, 0.8 * hs(To))[1]
    steady = (CAO * F_U + CQV * (FAN * 0.2 + (F_LEAK - 1) * LEAK)) * (16.1 - 5) / HEAT
    assert (fan(True, 0.0) > fan(False, 0.0) + 0.05).all()
    np.testing.assert_allclose(fan(True, steady), fan(False, steady), atol=1e-9)


def test_lamp_does_not_flicker():
    """温度在 25 ℃ 附近受噪声影响波动时，补光灯不应反复启停"""
    c, g, on = Controller((1, 4)), np.random.default_rng(0), []
    for i in range(15 * 60, 19 * 60):
        T = 25 + 0.15 * g.standard_normal((1, 4))
        on.append(c.step(i, T, np.full((1, 4), 80.0), np.full((1, 4), 700.0), np.full((1, 4), 75.0), 0.0, np.full((1, 1), 15.0), 0.6 * hs(np.full((1, 1), 15.0)))['lamp'])
    assert (np.abs(np.diff(on, axis=0)).sum(0) <= 1).all()


def test_joint_covariance_stays_valid():
    """协方差矩阵始终对称且半正定"""
    keep = []

    class Spy(JointCar):
        def step(self, i, *a):
            super().step(i, *a)
            if i % 200 == 0:
                keep.append(self.C.copy())
    run([1, 2], days=3, skip=1, fix=Spy)
    C = np.moveaxis(np.stack(keep), (1, 2), (-2, -1))
    assert np.allclose(C, np.swapaxes(C, -1, -2), atol=1e-9)
    assert np.linalg.eigvalsh(C).min() > -1e-9


if __name__ == '__main__':
    for g in GOLD.values():
        r = run(range(*g['seeds']), **g['args'])
        g['result'] = {k: [None if np.isnan(x) else float(x) for x in np.asarray(r[k], float)] for k in r}
    FILE.write_text(json.dumps(GOLD, ensure_ascii=False), encoding='utf-8')
    print('已重新生成', FILE)
