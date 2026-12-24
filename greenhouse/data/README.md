# 日光温室生菜的实测数据

来源：Sun Weituo, Lu Chungui, Coules Anne, Wei Xiaoming, Zheng Wengang. *Raw data and source code for: A full-scale climate model of the Chinese solar greenhouse*. Mendeley Data, V2, 2026. [doi:10.17632/x67mw8fwd2.2](https://doi.org/10.17632/x67mw8fwd2.2)

许可：数据采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，与本仓库代码的 MIT 许可相互独立。

`raw/` 为原始文件，未作修改。`convert.py` 将各工作表按时间合并，时间对齐至整 5 min，并简化列名。数值保留 4 位小数，未作插补或剔除。

| 文件 | 内容 |
|---|---|
| `exp2020.csv` | 2020 年 4 月 9 日～5 月 14 日（暖季），采样间隔 5 min |
| `exp2022.csv` | 2022 年 1 月 30 日～3 月 16 日（冷季），采样间隔 5 min |
| `exp2020_crop.csv`、`exp2022_crop.csv` | 叶面积指数 `LAI` 和干重 `Xd`（kg/m²），间隔 5 天，取自原始文件的生长汇总表 |

| 列 | 含义 |
|---|---|
| `time` | 时间 |
| `Co` `To` `RHo` `Go` `wind` | 室外：CO₂（ppm）、温度（℃）、相对湿度（%）、太阳辐射（W/m²）、风速（m/s） |
| `blanket` `roof` `side` | 保温被、顶通风口、侧通风口的开度（%） |
| `C` `T` `RH` `G` | 室内：CO₂（ppm）、温度（℃）、相对湿度（%）、太阳辐射（W/m²） |
