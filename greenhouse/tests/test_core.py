"""主干的测试。运行：python -m pytest tests -q"""
import json
from pathlib import Path
import numpy as np
import pytest
from params import *
from house import hs, climate
from controller import PI, tune_pi
from car import Model, JointCar
from sim import run

GOLD = json.loads((Path(__file__).parent / 'golden.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('name', list(GOLD))
def test_same_as_trial(name):
    """拆成模块后，和方案里的试算程序算出来的一样（golden.json 由试算程序生成）"""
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
    """相邻两区之间换热换气，总量不变：把和室外的交换、设备都去掉，4 个区的总变化应当是 0"""
    T, X = np.array([[14.0, 18, 22, 16]]), np.full((1, 4), CO2_OUT)
    H = np.array([[0.008, 0.012, 0.010, 0.009]])
    off = dict(heat=0, lamp=0, mist=0, vent=0, shade=0, co2=0)
    zero = np.zeros(4)
    a = climate(T, H, X, off, 0, T, H, f_ev=zero, f_u=zero, f_leak=zero)
    assert abs(a[0].sum()) < 1e-12 and abs(a[1].sum()) < 1e-15
    assert np.abs(a[0]).max() > 0


def test_pi_does_not_wind_up():
    """输出顶到头时停止积分：误差变号后，输出应当马上离开上限"""
    p = PI(0.2, 2640, (1,))
    for _ in range(2000):
        p.step(np.array([10.0]))
    assert p.step(np.array([-1.0]))[0] < 1


def drive(model, n=600):
    """给模型一段变化的输入"""
    for i in range(n):
        T = np.array([[16 + 3 * np.sin(i / 200)]]) * np.ones((1, 4))
        u = dict(fan=np.full((1, 4), 0.3 + 0.2 * np.sin(i / 90)), window=0, mist=0)
        model.advance(T, u, 0.7 * hs(6.0))
    return model


@pytest.mark.parametrize('name,grad', [('a', 'Sa'), ('c', 'Sc')])
def test_model_sensitivity(name, grad):
    """模型湿度对两个系数的灵敏度，和直接改系数重算（有限差分）的结果一致"""
    H, d, out = np.full((1, 4), 0.01), 1e-4, []
    for s in (d, -d):
        m = Model(H)
        getattr(m, name)[:] += s
        out.append(drive(m).H)
    np.testing.assert_allclose(getattr(drive(Model(H)), grad), (out[0] - out[1]) / (2 * d), rtol=1e-3)


def test_joint_covariance_stays_valid():
    """协方差始终对称、半正定"""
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
