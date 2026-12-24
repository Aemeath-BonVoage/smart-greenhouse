"""把 Python 里的参数写成 C 的头文件，保证两边用的是同一套数。改了参数以后运行一次：python export_c.py"""
from pathlib import Path
import params as p
from car import Car, JointCar, Model
from controller import tune_pi

TH = JointCar((1, p.Z), None).th.item()
OUT = Path(__file__).resolve().parents[1] / 'firmware/components/gh_core/include/gh_params.h'

NAMES = [                                                                # (params.py 里的名字，说明)
    ('CQ', '热容 J/(m2 K)'), ('CAO', '散热 W/(m2 K)'), ('CQV', '空气热容 J/(m3 K)'), ('CRAD', '吸收日照的比例'), ('CH', '平均高度 m'),
    ('LEAK', '漏风 m/s'), ('CEV', '蒸腾系数 m/s'), ('PHO', '光合用光的效率 kg/J'), ('GAM', 'CO2 降到这个浓度光合就停 kg/m3'),
    ('MIX_V', '相邻两区的换气 m/s'), ('HEAT', '最大加热 W/m2'), ('FAN', '风机的最大通风 m/s'), ('WINDOW', '侧窗的最大通风 m/s'), ('SHADE', '遮阳挡掉的光'),
    ('MIST', '最大喷雾 kg/(m2 s)'), ('PAR', '1 W/m2 日照合棚内多少 umol/(m2 s)'), ('LAMP', '补光灯的光 umol/(m2 s)'),
    ('LAMP_W', '补光灯的热 W/m2'), ('LIGHT_SET', '每天的光照目标 mol/m2'), ('WORTH', '作物多吸收 1 kg CO2 的价值是气价的几倍'),
]
ARRAYS = [('F_EV', '各区作物多少不同'), ('F_U', '两头的区散热多'), ('F_LEAK', '靠门的 1 区漏风多'), ('ZONE_X', '测点离充电点多远 m')]


def num(x):
    s = f'{float(x):.9g}'
    return s + ('f' if '.' in s or 'e' in s else '.0f')


def text():
    t = tune_pi()
    out = ['// 由 greenhouse/export_c.py 生成，不要手改。数值和 greenhouse/params.py 一致', '#pragma once', '',
           f'#define GH_Z {p.Z}  // 区数', f'#define GH_DAY {p.DAY}  // 一天的分钟数', f'#define GH_DT {num(p.DT)}  // 控制周期 s', '']
    out += [f'#define GH_{k} {num(getattr(p, k))}  // {note}' for k, note in NAMES]
    out += ['']
    for k, note in ARRAYS:
        out.append(f'static const float GH_{k}[GH_Z] = {{{", ".join(num(x) for x in getattr(p, k))}}};  // {note}')
    out += ['', '// 三个 PI 的增益和积分时间，阶跃试验加 SIMC 公式算出来的']
    for name, k in (('温度', 'T'), ('湿度', 'RH'), ('CO2', 'C')):
        out.append(f'#define GH_KP_{k} {num(t[name][2])}  // {name}')
        out.append(f'#define GH_TI_{k} {num(t[name][3])}')
    out += ['', '// 核对用的滤波器']
    for k, v, note in (('R', Car.R, '小车一次测量的方差'), ('Q', Car.Q, '读偏每分钟增加的方差'), ('QA', JointCar.QA, '模型的系数每分钟增加的方差'),
                       ('RM', JointCar.RM, '模型自己的误差，方差至少这么大'), ('SD', JointCar.SD, '模型的系数一开始可能差多少'), ('TH', TH, '湿度读偏的方差超过它就派车'),
                       ('LIMIT', Model.LIMIT, '15 分钟里至少变这么多 %RH 才报警'), ('TIMES', Model.TIMES, '还要比平时大这么多倍')):
        out.append(f'#define GH_{k} {num(v)}  // {note}')
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text(), encoding='utf-8', newline='\n')
    print('写好了', OUT)
