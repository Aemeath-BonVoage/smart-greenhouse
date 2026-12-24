"""将日光温室生菜的原始 Excel 数据转换为 CSV，仅需运行一次：python -I data/convert.py

数据：Sun W. 等，Raw data and source code for: A full-scale climate model of the Chinese solar greenhouse，
Mendeley Data，doi:10.17632/x67mw8fwd2.2，许可 CC BY 4.0。原始文件位于 raw/，未作修改。

exp2020：2020 年 4 月 9 日～5 月 14 日（暖季）；exp2022：2022 年 1 月 30 日～3 月 16 日（冷季）。采样间隔 5 min。
"""
import csv
import datetime as dt
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
RID = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
SHEETS = {                                                               # 工作表名：各列的新名称
    'Outdoor climate': ['Co', 'To', 'RHo', 'Go', 'wind'],                # 室外 CO2 ppm，温度 ℃，相对湿度 %，太阳辐射 W/m²，风速 m/s
    'Controls': ['blanket', 'roof', 'side'],                             # 保温被、顶通风口、侧通风口的开度 %
    'Greenhouse climate': ['C', 'T', 'RH', 'G'],                         # 室内 CO2 ppm，温度 ℃，相对湿度 %，太阳辐射 W/m²
}
CROP = 'Lettuce growth summary_Sim'


def sheets(path):
    """直接解析 xlsx 中的 XML，不依赖 openpyxl。返回 {工作表名: 行的列表}，每行按列号索引单元格"""
    z = zipfile.ZipFile(path)
    text = []
    if 'xl/sharedStrings.xml' in z.namelist():
        text = [''.join(t.text or '' for t in s.iter('{%s}t' % NS['m'])) for s in ET.fromstring(z.read('xl/sharedStrings.xml'))]
    rel = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
    out = {}
    for s in ET.fromstring(z.read('xl/workbook.xml')).find('m:sheets', NS):
        rows = []
        for r in ET.fromstring(z.read('xl/' + rel[s.get(RID)].lstrip('/').replace('xl/', ''))).find('m:sheetData', NS):
            row = {}
            for c in r.findall('m:c', NS):
                v = c.find('m:v', NS)
                if v is None:
                    continue
                k = 0
                for ch in re.match(r'[A-Z]+', c.get('r')).group():
                    k = k * 26 + ord(ch) - 64
                row[k - 1] = text[int(v.text)] if c.get('t') == 's' else v.text
            rows.append(row)
        out[s.get('name')] = rows
    return out


def number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def grid(serial):
    """Excel 日期对齐至最近的整 5 min，返回以 5 min 计的序号"""
    return round(serial * 288)


def stamp(k):
    return (dt.datetime(1899, 12, 30) + dt.timedelta(minutes=5 * k)).strftime('%Y-%m-%d %H:%M')


for year, name in ((2020, 'ClimateCropControl_Exp_v1.xlsx'), (2022, 'ClimateCropControl_Exp_v2.xlsx')):
    book, table = sheets(HERE / 'raw' / name), {}
    for sheet, cols in SHEETS.items():
        for row in book[sheet][1:]:
            t = number(row.get(0))
            if t:
                table.setdefault(grid(t), {}).update({c: number(row.get(i + 1)) for i, c in enumerate(cols)})
    cols = [c for s in SHEETS.values() for c in s]
    ks = range(min(table), max(table) + 1)
    with open(HERE / f'exp{year}.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['time'] + cols)
        for k in ks:
            w.writerow([stamp(k)] + ['' if table.get(k, {}).get(c) is None else round(table[k][c], 4) for c in cols])
    head = [str(book[CROP][0].get(i, '')).split('[')[0].strip() for i in range(11)]
    lai, dry = head.index('LAI'), head.index('Xd')
    with open(HERE / f'exp{year}_crop.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['time', 'LAI', 'Xd'])                                # 叶面积指数，干重 kg/m²
        for row in book[CROP][1:]:
            if number(row.get(0)):
                w.writerow([stamp(grid(number(row[0]))), number(row.get(lai)), number(row.get(dry))])
    print(year, stamp(ks[0]), '～', stamp(ks[-1]), '共', len(ks), '行；缺失值', {c: sum(table.get(k, {}).get(c) is None for k in ks) for c in cols})
