"""生成网页端的演示数据，供未连接后端时使用。用法：python record.py，结果写入 web/public/demo.json。

由电脑端控制器（pc.py，与 ESP32 使用同一份 C 代码）运行此前一周和当日全天，再将产生的消息发送至后端，由后端判定报警。运行前须编译后端。
"""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'firmware')]
from params import *                                                     # noqa: E402,F403
from pc import DRIFT, MINE, STORY, history                               # noqa: E402
from plant import Mqtt, today                                            # noqa: E402
from test_esp32 import free                                              # noqa: E402
from test_server import Rig, until                                       # noqa: E402

DEMO = ROOT / 'web/public/demo.json'
# 当日预设的事件，字段同 pc.STORY
ACTS = [(0, 9 * 60, 'jump', 2, 0, 6), (0, 12 * 60, 'swap', 2, 5, 0), (0, 14 * 60 + 30, 'door', 3, 30, 0), (0, 17 * 60, 'splash', 4, 20, 0),
        (0, 20 * 60 + 30, 'mute', 1, 25, 0)]
FORM = dict(T=1, RH=1, CO2=0, soil=1, RHfix=1, CO2fix=0, sd=2, light=1, doubt=0, lost=0, guard=0, manual=0)


def column(values, digits=0):
    """一列数值；整列相同时仅保留一个"""
    out = [round(float(x), digits) if digits else round(float(x)) for x in values]
    return out[0] if len(set(out)) == 1 else out


def judged(said):
    """将消息发送至后端，返回后端判定的报警和设置"""
    with TemporaryDirectory() as tmp:
        rig = Rig(Path(tmp), port=free(), http=free())
        rig.open()
        try:
            bus, last = Mqtt('127.0.0.1', rig.port), [d for k, d in said if k == 'state'][-1]['t']
            bus.replay(said)
            until(lambda: (rig.get('state')['state'] or {}).get('t') == last, 60)
            return rig.get('alarms?limit=200'), rig.get('settings')
        finally:
            rig.close()


def main():
    now, day = today(), today() - 7 * DAY
    h = history(until=DAY - 1, story=STORY + ACTS, drift=DRIFT)
    S, V, E = ([d for k, d in h['said'] if k == topic] for topic in ('state', 'truth', 'event'))
    alarms, settings = judged(h['said'])
    alarms = [{k: v for k, v in a.items() if k != 'house'} | dict(seen='管理员' if a['t'] < now else None) for a in alarms]
    settings.pop('notify')
    zones = [dict({k: column([s['zones'][z][k] for s in S], n) for k, n in FORM.items()}, u=[column([s['zones'][z]['u'][d] for s in S], 2) for d in range(8)])
             for z in range(Z)]
    demo = dict(t=day, play=now + 8 * 60, plan=[list(slot) for slot in MINE], out={k: column([s['out'][k] for s in S], n) for k, n in dict(T=1, RH=1, G=0).items()},
                zones=zones, truth=[{k: column([v['zones'][z][k] for v in V], n) for k, n in dict(T=1, RH=1, CO2=0, soil=1).items()} for z in range(Z)],
                events=E, alarms=alarms, car=h['car'], settings=settings, info=dict(version='1.0.1', chip='ESP32 v3.0', ip='10.0.2.15', boot='power'),
                acts=[dict(type=kind, zone=zone, **{'from': now + m, 'to': now + m + long}, value=value) for _, m, kind, zone, long, value in ACTS])
    DEMO.write_text(json.dumps(demo, ensure_ascii=False, separators=(',', ':')), encoding='utf-8', newline='\n')
    print(f'已生成 {len(S)} 分钟数据，{len(E)} 个事件，{len(alarms)} 条报警，{DEMO.stat().st_size / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
