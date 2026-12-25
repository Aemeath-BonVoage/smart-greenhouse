"""由 Python 参数生成 C 头文件，保证两种实现使用同一组参数。修改参数后须重新运行：python export_c.py"""
from pathlib import Path
import params as p
from car import Car, JointCar, Model
from controller import tune_pi

TH = JointCar((1, p.Z), None).th.item()
OUT = Path(__file__).resolve().parents[1] / 'firmware/components/gh_core/include/gh_params.h'

NAMES = [                                                                # (params.py 中的参数名，说明)
    ('CQ', '热容 J/(m²·K)'), ('CAO', '围护结构传热系数 W/(m²·K)'), ('CQV', '空气体积热容 J/(m³·K)'), ('CRAD', '太阳辐射吸收比例'),
    ('CH', '平均高度 m'), ('LEAK', '漏风量 m/s'), ('CEV', '蒸腾系数 m/s'), ('PHO', '光能利用效率 kg/J'), ('GAM', 'CO2 补偿点 kg/m³'),
    ('MIX_V', '相邻分区的换气系数 m/s'), ('HEAT', '最大加热功率 W/m²'), ('FAN', '风机最大通风量 m/s'), ('WINDOW', '侧窗最大通风量 m/s'),
    ('SHADE', '遮阳网的遮光率'), ('MIST', '最大喷雾量 kg/(m²·s)'), ('PAR', '1 W/m² 室外太阳辐射对应的室内光量子通量密度 µmol/(m²·s)'),
    ('LAMP', '补光灯的光量子通量密度 µmol/(m²·s)'), ('LAMP_W', '补光灯功率 W/m²'), ('LIGHT_SET', '日累计光照目标 mol/m²'),
    ('WORTH', '作物多吸收 1 kg CO2 的价值与 CO2 价格之比'),
]
ARRAYS = [('F_EV', '蒸腾的分区系数，各分区作物量不同'), ('F_U', '散热的分区系数，两端分区散热较大'),
          ('F_LEAK', '漏风的分区系数，1 区靠门、漏风较大'), ('ZONE_X', '测点至充电点的距离 m')]


def num(x):
    s = f'{float(x):.9g}'
    return s + ('f' if '.' in s or 'e' in s else '.0f')


def text():
    t = tune_pi()
    out = ['// 由 greenhouse/export_c.py 自动生成，请勿手动修改。数值与 greenhouse/params.py 一致', '#pragma once', '',
           f'#define GH_Z {p.Z}  // 分区数', f'#define GH_DAY {p.DAY}  // 每日分钟数', f'#define GH_DT {num(p.DT)}  // 控制周期 s', '']
    out += [f'#define GH_{k} {num(getattr(p, k))}  // {note}' for k, note in NAMES]
    out += ['']
    for k, note in ARRAYS:
        out.append(f'static const float GH_{k}[GH_Z] = {{{", ".join(num(x) for x in getattr(p, k))}}};  // {note}')
    out += ['', '// 三个 PI 回路的增益和积分时间，由阶跃试验与 SIMC 公式整定']
    for name, k in (('温度', 'T'), ('湿度', 'RH'), ('CO2', 'C')):
        out.append(f'#define GH_KP_{k} {num(t[name][2])}  // {name}')
        out.append(f'#define GH_TI_{k} {num(t[name][3])}')
    out += ['', '// 校准滤波器的参数']
    for k, v, note in (('R', Car.R, '小车单次测量的噪声方差'), ('Q', Car.Q, '偏差每分钟的过程噪声方差'), ('QA', JointCar.QA, '模型系数每分钟的过程噪声方差'),
                       ('RM', JointCar.RM, '模型误差方差的下限'), ('SD', JointCar.SD, '模型系数初始误差的标准差'), ('TH', TH, '派车阈值：湿度偏差估计的方差'),
                       ('GATE', JointCar.GATE, '现场测量与原估计之差超过标准差的该倍数时，以本次测量为准'),
                       ('LIMIT', Model.LIMIT, '突变阈值的下限 %RH'), ('TIMES', Model.TIMES, '突变阈值与残差日常跳变标准差之比')):
        out.append(f'#define GH_{k} {num(v)}  // {note}')
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text(), encoding='utf-8', newline='\n')
    print('已生成', OUT)
