# 日光温室生菜的实测数据

出处：Sun Weituo, Lu Chungui, Coules Anne, Wei Xiaoming, Zheng Wengang. *Raw data and source code for: A full-scale climate model of the Chinese solar greenhouse*. Mendeley Data, V2, 2026. [doi:10.17632/x67mw8fwd2.2](https://doi.org/10.17632/x67mw8fwd2.2)

许可：[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，和本仓库代码的 MIT 许可分开。

`raw/` 里是原始文件，没有改动。`convert.py` 做了三件事：把几张工作表按时间合成一张，时间对到整 5 分钟，列名改短。数值只保留到小数点后 4 位，没有补数或剔除。

| 文件 | 内容 |
|---|---|
| `exp2020.csv` | 2020 年 4 月 9 日到 5 月 14 日（暖季），5 分钟一条 |
| `exp2022.csv` | 2022 年 1 月 30 日到 3 月 16 日（冷季），5 分钟一条 |
| `exp2020_crop.csv`、`exp2022_crop.csv` | 每 5 天一次的叶面积指数 `LAI` 和干重 `Xd`（kg/m²），来自原文件的生长汇总表 |

| 列 | 含义 |
|---|---|
| `time` | 时间 |
| `Co` `To` `RHo` `Go` `wind` | 室外：CO₂（ppm）、温度（℃）、相对湿度（%）、太阳辐射（W/m²）、风速（m/s） |
| `blanket` `roof` `side` | 保温被、顶通风口、侧通风口的开度（%） |
| `C` `T` `RH` `G` | 棚内：CO₂（ppm）、温度（℃）、相对湿度（%）、太阳辐射（W/m²） |
