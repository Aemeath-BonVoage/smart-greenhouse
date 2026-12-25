"""固定传感器：每个分区一套，测量湿度、温度、CO2 和土壤水分。湿度和 CO2 传感器存在偏差，并随时间漂移。"""
import numpy as np
from params import *
from house import hs, ppm


class Sensors:
    """noise：标准正态噪声，形状 (n, 4, S, Z)，依次用于湿度、温度、CO2 和土壤水分。fault：偏差参数，None 表示传感器无偏差。

    湿度：初始偏差为 b0；自第 t0 天起在 dur 天内线性漂移 b_end；自第 jt 步起，jz 区叠加偏差突变 jump。
    CO2：在同一时段内线性漂移 c_end。
    """
    def __init__(self, noise, fault=None):
        self.noise, self.fault = noise, fault

    def bias(self, i):
        """当前时刻的偏差真值，形状 (2, S, Z)：湿度 %RH，CO2 ppm；对控制器未知"""
        S = self.noise.shape[2]
        b, f = np.zeros((2, S, Z)), self.fault
        if f:
            slow = np.clip((i / DAY - f['t0']) / f['dur'], 0, 1)
            b[0] = f['b0'] + f['b_end'] * slow
            b[0, np.arange(S), f['jz']] += f['jump'] * (i >= f['jt'])
            b[1] = f['c_end'] * slow
        return b

    def renew(self, z):
        """更换 z 区（自 0 起）的湿度传感器：清除该区湿度的初始偏差、漂移和突变，CO2 漂移不变"""
        f = self.fault
        if f:
            f['b0'][:, z] = f['b_end'][:, z] = 0
            f['jump'] = np.where(f['jz'] == z, 0, f['jump'])

    def read(self, i, house):
        """返回字典：rh、C 为真值，y、yT、yC、soil 为读数，bias 为偏差真值"""
        e, b = self.noise[i % len(self.noise)], self.bias(i)
        rh, C = 100 * house.H / hs(house.T), ppm(house.X, house.T)
        return dict(rh=rh, C=C, bias=b, y=rh + b[0] + 0.5 * e[0], yT=house.T + 0.1 * e[1], yC=C + b[1] + 20 * e[2],
                    soil=100 * house.W / SOIL + e[3])
