"""结果文件的测试：内容完整，且可以复现。运行：python -m pytest tests/test_results.py -q"""
import json
import numpy as np
import pytest
from experiments import CASES, CUT, ENVS, EXTRA, FRESH, KEYS, MAIN, METHODS, OUT, job_extra, job_sweep, plain
from sim import run


def load(name):
    return json.loads((OUT / name).read_text(encoding='utf-8'))


def test_main():
    V = load('main.json')
    assert list(V) == list(CASES) and all(len(x) == len(MAIN) for r in V.values() for x in r.values())
    name = '有偏差，联合校准'
    r = plain(run(MAIN[:2], **CASES[name]))
    for k in r:
        np.testing.assert_allclose(np.array(r[k], float), np.array(V[name][k][:2], float), rtol=1e-3, atol=1e-3, err_msg=k)


@pytest.mark.parametrize('j', [4, 9], ids=['Hurst 方法', '联合校准'])
def test_innovation(j):
    rows = load('innovation.json')
    assert [(r['env'], r['method'], r['th']) for r in rows] == [(e, m, th) for e in ENVS for m, ths in METHODS.items() for th in ths]
    assert all(len(r[k]) == len(FRESH) for r in rows for k in KEYS)
    r = rows[j]
    again = job_sweep((r['env'], r['method'], r['th'], list(FRESH[:2])))
    for k in KEYS:
        np.testing.assert_allclose(np.array(again[k], float), np.array(r[k][:2], float), rtol=1e-3, atol=1e-3, err_msg=k)


def test_ablation():
    rows = load('ablation.json')
    assert [(r['env'], r['method']) for r in rows] == [(e, m) for e in ENVS for m in CUT]
    same = [r for r in load('innovation.json') if r['method'] == 'joint' and r['th'] == 1.2]
    full = [r for r in rows if r['method'] == '完整方法']
    assert [r['err'] for r in same] == [r['err'] for r in full]


def test_extra():
    rows, same = load('extra.json'), load('innovation.json')
    assert list(rows) == list(EXTRA) and all(len(x) == len(FRESH) for r in rows.values() for x in r.values())
    for name, method, th in (('按需校准', 'need', 1.0), ('联合校准', 'joint', 1.2)):
        assert rows[name]['err'] == next(r['err'] for r in same if (r['env'], r['method'], r['th']) == ('标称工况', method, th))
    assert all(a <= b for r in rows.values() for a, b in zip(r['rings'], r['visits']))
    name = '漂移速度和过程噪声方差均取 1/5，联合校准'
    again = job_extra((name, list(FRESH[:2])))
    for k in again:
        np.testing.assert_allclose(np.array(again[k], float), np.array(rows[name][k][:2], float), rtol=1e-3, atol=1e-3, err_msg=k)
