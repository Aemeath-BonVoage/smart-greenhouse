"""固定传感器：每区一套，测湿度、温度、CO2 和土壤水分。湿度和 CO2 会读偏。"""
import numpy as np
from params import *
from house import hs, ppm


class Sensors:
    """noise：标准正态噪声，形状 (n, 4, S, Z)，依次给湿度、温度、CO2、土壤水分。fault：读偏的参数，None 表示传感器正常。

    湿度：一开始就差 b0；从第 t0 天起，用 dur 天慢慢再偏 b_end；第 jt 步起，jz 区突然再偏 jump。
    CO2：同一段时间里慢慢偏 c_end。
    """
    def __init__(self, noise, fault=None):
        self.noise, self.fault = noise, fault

    def bias(self, i):
        """这一刻的真实读偏，形状 (2, S, Z)：湿度 %RH，CO2 ppm。控制程序不知道"""
        S = self.noise.shape[2]
        b, f = np.zeros((2, S, Z)), self.fault
        if f:
            slow = np.clip((i / DAY - f['t0']) / f['dur'], 0, 1)
            b[0] = f['b0'] + f['b_end'] * slow
            b[0, np.arange(S), f['jz']] += f['jump'] * (i >= f['jt'])
            b[1] = f['c_end'] * slow
        return b

    def read(self, i, house):
        """返回一个字典：rh、C 是真值；y、yT、yC、soil 是读数；bias 是读偏"""
        e, b = self.noise[i % len(self.noise)], self.bias(i)
        rh, C = 100 * house.H / hs(house.T), ppm(house.X, house.T)
        return dict(rh=rh, C=C, bias=b, y=rh + b[0] + 0.5 * e[0], yT=house.T + 0.1 * e[1], yC=C + b[1] + 20 * e[2],
                    soil=100 * house.W / SOIL + e[3])
