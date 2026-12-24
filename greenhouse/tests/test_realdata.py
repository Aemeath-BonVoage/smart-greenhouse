"""实测数据检验的测试。运行：python -m pytest tests/test_realdata.py -q"""
import numpy as np
import pytest
from params import *
from car import Car, JointCar
from experiments import FRESH
from realdata import SolarHouse, KnownSensor, load, follow, fit, replay, read, at, OTHER, STARTS

P = [5e-4, 1.5e-3, 0.3]


def first(year, days):
    return {k: v[:days * DAY] for k, v in load(year).items()}


@pytest.mark.parametrize('year', OTHER)
def test_data(year):
    """插值后无缺失值，开度均在 0～1 之间，各数据段均满 14 天"""
    m = load(year)
    assert all(np.isfinite(v).all() for v in m.values())
    assert all(0 <= m[k].min() and m[k].max() <= 1 for k in ('blanket', 'open'))
    assert (max(STARTS[year]) + 14) * DAY <= len(m['T'])


@pytest.mark.parametrize('j', [0, 1], ids=['蒸腾', '通风'])
def test_sensitivity(j):
    """水汽浓度对两个系数的灵敏度与有限差分结果一致。所选时段包含通风和结露过程"""
    m, d = first(2022, 1), 1e-4

    def drive(s):
        q = SolarHouse(np.full((1, 1), 0.008), P)
        q.k[j] += s
        for i in range(870):                                             # 终止于通风口开启的时刻
            q.advance(m['T'][i], {k: m[k][i] for k in ('open', 'wind', 'blanket', 'To')}, m['Ho'][i])
        return q
    assert m['open'][869] > 0
    np.testing.assert_allclose(drive(0).S[j], (drive(d).H - drive(-d).H) / (2 * d), rtol=1e-3)


def test_fit_recovers_parameters():
    """真值由模型自身生成时，应能拟合出原参数"""
    m = first(2022, 2)
    np.testing.assert_allclose(fit(dict(m, RH=follow(m, P)[:, 0])), P, rtol=0.03)


def test_calibration_uses_only_the_past():
    """在线校准不使用未来数据：改变后一天的真值，前一天的结果不变"""
    m = first(2020, 2)
    late = dict(m, RH=np.where(np.arange(2 * DAY) < DAY, m['RH'], 50.0))
    a, b = (follow(q, P, KnownSensor((1, 1))) for q in (m, late))
    assert (a[:DAY] == b[:DAY]).all() and not np.allclose(a, b)


def test_works_when_model_is_right():
    """检验回放程序：模型完全准确时，联合校准应与仿真中一致，派车较少、误差较小、无误报，突变得到及时校正"""
    m = first(2020, 14)
    m = dict(m, RH=np.clip(follow(m, P)[:, 0], 0, 100))
    joint, need = (replay(m, P, [(s, 0) for s in range(6)], f, th) for f, th in ((JointCar, 1.2), (Car, 4.0)))
    assert joint['visits'].mean() < need['visits'].mean() and joint['err'].mean() < need['err'].mean()
    assert joint['false'].sum() == 0 and joint['caught'].all() and joint['delay'].max() < 20


def test_interpolation_between_thresholds():
    rows = [dict(visits=[v], err=[e]) for v, e in ((1, 1.0), (4, 0.4), (0.5, 2.0))]
    assert abs(at(rows, 2)[0] - 0.7) < 1e-12 and np.isnan(at(rows, 8)[0])


def test_saved_results():
    """已保存的结果可以复现"""
    d = read()
    row, = [r for r in d['car'] if (r['data'], r['method'], r['th']) == (2020, 'joint', 1.2)]
    r = replay(load(2020), np.array(d['fit']['2022']), [(FRESH[0], c) for c in STARTS[2020]], JointCar, 1.2)
    for k in ('visits', 'err', 'false'):
        np.testing.assert_allclose(r[k], row[k][:4], atol=1e-3)
