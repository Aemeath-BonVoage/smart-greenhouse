# 智慧大棚（仿真研究）

给冬天种生菜的大棚做一套自动控制：测温度、湿度、CO₂、土壤水分和日照，控制加热、通风、喷雾、遮阳、补光、补 CO₂ 和浇水。

重点回答一个问题：湿度和 CO₂ 传感器用久了会读偏，怎样让一辆巡检小车用尽量少的次数把它们核对准，使控制不跟着跑偏。

**全部是仿真，没有实物。** 大棚、天气、传感器和小车都由程序模拟，公开的实测数据只用来检验大棚模型。

## 进度

| 步骤 | 内容 | 状态 |
|---|---|---|
| 1 | 大棚仿真、控制器、小车核对办法和对比试验（Python） | 主体已完成，正在做论文方法对照和实测数据检验 |
| 2 | 把控制程序写成 ESP32 固件（C、FreeRTOS），在仿真器 QEMU 里运行 | 未开始 |
| 3 | 后端、网页和三维画面 | 未开始 |

结果正在复核，核对完再写到这里。

## 目录

| 位置 | 内容 |
|---|---|
| `greenhouse/params.py` | 全部参数 |
| `greenhouse/house.py` | 大棚：4 个区的温度、水汽、CO₂ 和土壤水分 |
| `greenhouse/sensors.py` | 固定传感器和它们的读偏 |
| `greenhouse/controller.py` | 控制器：前馈 + PI，以及作对照的阈值开关 |
| `greenhouse/car.py` | 小车和几种核对办法 |
| `greenhouse/sim.py` | 把上面几块连起来，一分钟一步往前算 |
| `greenhouse/experiments.py` | 对比试验，结果存到 `greenhouse/results/` |
| `greenhouse/data/` | 实测数据，[出处和许可](greenhouse/data/README.md) |

## 运行

用 Python 3.13 试过。

```
pip install -r requirements.txt
cd greenhouse
python -m pytest tests -q
python experiments.py all
```

## 许可

代码用 [MIT](LICENSE)。`greenhouse/data/` 里的实测数据是别人公开的，用 CC BY 4.0，出处见[数据说明](greenhouse/data/README.md)。
