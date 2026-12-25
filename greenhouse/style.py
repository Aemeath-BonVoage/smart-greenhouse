"""论文插图的统一样式。用法：from style import *

图幅按 IEEE 与 Nature 的栏宽设定：单栏 89 mm，双栏 181 mm；字号 6.5～8 pt，线宽不小于 0.5 pt。
坐标轴采用“量/单位”格式，变量用斜体，单位用正体，范围用“～”。
"""
import re
from pathlib import Path
import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.offsetbox import AnnotationBbox, HPacker, TextArea
from matplotlib.patches import Circle, Ellipse, Polygon, Rectangle

MM = 1 / 25.4
ONE, TWO = 89 * MM, 181 * MM                                             # 单栏、双栏宽度，英寸
PURPLE, GOLD, GRAY, LIGHT, INK = '#63065F', '#B88029', '#8A8490', '#E9E5EB', '#2A2430'      # 重点、对照、次要、底色、文字
TINT, PALE = '#F4E9F3', '#F6F4F7'                                        # 重点底色、分组底色。不使用透明度，以兼容不支持透明的软件
FIG = Path(__file__).parent / 'figures'

plt.rcParams.update({
    'font.family': ['Arial', 'Microsoft YaHei', 'Segoe UI'], 'axes.unicode_minus': False, 'mathtext.fontset': 'stix',
    'font.size': 7, 'axes.labelsize': 7, 'axes.titlesize': 7, 'legend.fontsize': 7, 'xtick.labelsize': 7, 'ytick.labelsize': 7,
    'text.color': INK, 'axes.labelcolor': INK, 'xtick.color': INK, 'ytick.color': INK, 'axes.edgecolor': INK,
    'axes.linewidth': 0.6, 'hatch.linewidth': 0.5, 'xtick.major.width': 0.6, 'ytick.major.width': 0.6, 'xtick.major.size': 2.5, 'ytick.major.size': 2.5,
    'xtick.minor.width': 0.5, 'xtick.minor.size': 1.5,
    'xtick.major.pad': 2.5, 'ytick.major.pad': 2.5, 'axes.labelpad': 3, 'axes.titlepad': 4, 'axes.titlelocation': 'left',
    'axes.spines.top': False, 'axes.spines.right': False, 'axes.axisbelow': True, 'lines.linewidth': 1.0, 'patch.linewidth': 0.6,
    'legend.frameon': False, 'legend.handlelength': 1.4, 'legend.borderaxespad': 0.2, 'legend.labelspacing': 0.3,
    'savefig.facecolor': 'white', 'pdf.fonttype': 42, 'svg.fonttype': 'none',
})


def canvas(width, height):
    """新建图幅，宽、高单位为 mm。分辨率与输出一致，使文字尺寸的计算准确"""
    return plt.figure(figsize=(width * MM, height * MM), dpi=600)


def panel(fig, x, y, w, h, name='', title='', out=0, **kw):
    """在距左上角 (x, y) mm 处放置 w × h mm 的坐标框。name 为子图编号（8 pt 粗体），title 为子图标题，out 为编号左移的距离，mm"""
    W, H = fig.get_size_inches() / MM
    ax = fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H], **kw)
    if name or title:
        fig.text((x - out) / W, 1 - (y - 1.6) / H, name, weight='bold', size=8, va='baseline')
        fig.text((x - out + 3.2 * bool(name)) / W, 1 - (y - 1.6) / H, title, va='baseline')
    return ax


def board(fig, x, y, w, h, name='', title='', out=0):
    """示意图画板，坐标单位为 mm，原点位于左上角"""
    ax = panel(fig, x, y, w, h, name, title, out)
    ax.set(xlim=(0, w), ylim=(h, 0))
    ax.axis('off')
    return ax


# ---- 示意图 ----
def words(ax, x, y, text, ha='center', size=6.5, color=INK, weight='normal'):
    """一行文字，(x, y) 为其中部。$…$ 内为公式；公式字体不含汉字，因此与汉字分开排版，按基线对齐"""
    if '$' not in text:
        ax.text(x, y, text, ha=ha, va='center_baseline', size=size, color=color, weight=weight)
        return
    parts = [s for s in re.split(r'(\$[^$]+\$)', text) if s]
    line = HPacker(align='baseline', pad=0, sep=0, children=[TextArea(s, textprops=dict(size=size + 0.8 * (s[0] == '$'), color=color, weight=weight)) for s in parts])
    char, pen = TextArea('字', textprops=dict(size=size)), ax.figure.canvas.get_renderer()
    line.set_figure(ax.figure)
    char.set_figure(ax.figure)
    a, b = line.get_bbox(pen), char.get_bbox(pen)                        # 以基线为零点的边界，竖直方向按汉字的中线对齐
    at = dict(left=0, center=0.5, right=1)[ha], (b.y1 / 2 - a.y0) / a.height
    ax.add_artist(AnnotationBbox(line, (x, y), frameon=False, pad=0, box_alignment=at, annotation_clip=False))


def group(ax, x, y, w, h, title, note='', at=2, new=False):
    """分组框：标题距左边 at mm，右上角可附说明"""
    ax.add_patch(Rectangle((x, y), w, h, fc=TINT if new else PALE, ec=PURPLE if new else GRAY, lw=1.0 if new else 0.6, joinstyle='miter', zorder=0))
    words(ax, x + at, y + 3.6, title, 'left', 7, weight='bold')
    words(ax, x + w - 2, y + 3.6, note, 'right')


def block(ax, x, y, w, h, *lines, new=False):
    """方框：首行为名称，其余为说明。new 表示联合校准增加的环节，以紫色标出"""
    ax.add_patch(Rectangle((x, y), w, h, fc=TINT if new else 'white', ec=PURPLE if new else INK, lw=1.0 if new else 0.7, joinstyle='miter', zorder=3))
    for i, s in enumerate(lines):
        words(ax, x + w / 2, y + h / 2 + 3.4 * (i - (len(lines) - 1) / 2), s, size=7 if i == 0 else 6.5)


def label(ax, *items):
    """信号名称：(x, y, 文字)，可附对齐方式，默认居中"""
    for x, y, text, *ha in items:
        words(ax, x, y, text, *ha)


def store(ax, x, y, w, h, *lines):
    """圆柱形，表示存储区"""
    look, turn = dict(fc='white', ec=INK, lw=0.7, zorder=3), np.linspace(np.pi, 0, 61)
    bottom = np.c_[x + w / 2 * (1 + np.cos(turn)), y + h - 1 + np.sin(turn)]
    ax.add_patch(Polygon([(x, y + 1), *bottom, (x + w, y + 1)], closed=False, **look))
    ax.add_patch(Ellipse((x + w / 2, y + 1), w, 2, **look))
    for i, s in enumerate(lines):
        words(ax, x + w / 2, y + h / 2 + 1 + 3.4 * (i - (len(lines) - 1) / 2), s)


JOIN = 2.1                                                               # 比较点半径，mm


def junction(ax, x, y):
    """比较点：正负号由调用者标在箭头旁"""
    ax.add_patch(Circle((x, y), JOIN, fc='white', ec=INK, lw=0.7, zorder=3))
    k = JOIN / 2 ** 0.5
    for s in (k, -k):
        ax.plot([x - k, x + k], [y - s, y + s], color=INK, lw=0.5, zorder=4, solid_capstyle='butt')


def dot(ax, x, y):
    """引出点"""
    ax.add_patch(Circle((x, y), 0.6, fc=INK, ec='none', zorder=4))


def wire(ax, *points, new=False, ls='-', ends='>'):
    """折线信号线。ends 为箭头：'>' 位于终点，'<>' 位于两端，'' 为无箭头"""
    P, color = np.array(points, float), PURPLE if new else INK
    for i, k in ((-1, -2), (0, 1))[:len(ends)]:
        d = (P[i] - P[k]) / np.hypot(*(P[i] - P[k]))
        base, side = P[i] - 2.2 * d, 0.75 * np.array([-d[1], d[0]])
        ax.add_patch(Polygon([P[i], base + side, base - side], fc=color, ec='none', zorder=3.5))
        P[i] = base + 0.2 * d
    ax.plot(*P.T, color=color, lw=1.0 if new else 0.8, ls=ls, solid_capstyle='butt', dash_capstyle='butt', solid_joinstyle='miter', dash_joinstyle='miter', zorder=2)


def save(fig, name):
    """输出矢量 PDF（文字可编辑）与 600 dpi PNG"""
    FIG.mkdir(exist_ok=True)
    fig.savefig(FIG / f'{name}.pdf', metadata=dict(CreationDate=None))                 # 不写入生成时间，重新绘制后内容不变
    fig.savefig(FIG / f'{name}.png')
    plt.close(fig)
