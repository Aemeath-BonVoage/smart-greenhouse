"""论文插图的统一样式。用法：from style import *

图幅按期刊栏宽设定：单栏 89 mm，双栏 181 mm；字号 7 pt，线宽不小于 0.5 pt，符合 Nature 与 IEEE 的要求。
坐标轴采用“量/单位”格式，变量用斜体，单位用正体，范围用“～”。
"""
from pathlib import Path
import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt

MM = 1 / 25.4
ONE, TWO = 89 * MM, 181 * MM                                             # 单栏、双栏宽度，英寸
PURPLE, GOLD, GRAY, LIGHT, INK = '#63065F', '#B88029', '#8A8490', '#E9E5EB', '#2A2430'      # 重点、对照、次要、底色、文字
WASH = '#E3D2E2'                                                         # 浅紫底色。不使用透明度，以兼容不支持透明的软件
FIG = Path(__file__).parent / 'figures'

plt.rcParams.update({
    'font.family': ['Arial', 'Microsoft YaHei', 'Segoe UI'], 'axes.unicode_minus': False, 'mathtext.fontset': 'stix',
    'font.size': 7, 'axes.labelsize': 7, 'axes.titlesize': 7, 'legend.fontsize': 7, 'xtick.labelsize': 7, 'ytick.labelsize': 7,
    'text.color': INK, 'axes.labelcolor': INK, 'xtick.color': INK, 'ytick.color': INK, 'axes.edgecolor': INK,
    'axes.linewidth': 0.6, 'xtick.major.width': 0.6, 'ytick.major.width': 0.6, 'xtick.major.size': 2.5, 'ytick.major.size': 2.5,
    'xtick.major.pad': 2.5, 'ytick.major.pad': 2.5, 'axes.labelpad': 3, 'axes.titlepad': 4, 'axes.titlelocation': 'left',
    'axes.spines.top': False, 'axes.spines.right': False, 'axes.axisbelow': True, 'lines.linewidth': 1.0, 'patch.linewidth': 0.6,
    'legend.frameon': False, 'legend.handlelength': 1.4, 'legend.borderaxespad': 0.2, 'legend.labelspacing': 0.3,
    'savefig.facecolor': 'white', 'pdf.fonttype': 42, 'svg.fonttype': 'none',
})


def canvas(width, height):
    """新建图幅，宽、高单位为 mm"""
    return plt.figure(figsize=(width * MM, height * MM))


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


def box(ax, x, y, w, h, title, text='', edge=INK, fill='white', bold=False, lw=0.7, size=7):
    """方框：一行标题，下方可附多行说明"""
    ax.add_patch(matplotlib.patches.FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0,rounding_size=1.2', fc=fill, ec=edge, lw=lw, clip_on=False))
    lines = text.split('\n') if text else []
    top = y + h / 2 - (3.3 * len(lines) + 0.7 * bool(lines)) / 2
    ax.text(x + w / 2, top, title, ha='center', va='center_baseline', weight='bold' if bold else 'normal', size=size)
    for i, line in enumerate(lines):
        ax.text(x + w / 2, top + 0.7 + 3.3 * (i + 1), line, ha='center', va='center_baseline', size=6.5)


def arrow(ax, *points, text='', at=0.5, dx=0, dy=0, color=INK, lw=0.8, ls='-', both=False, ha='center', va='center_baseline'):
    """折线箭头。文字位于第一段的 at 处，并偏移 (dx, dy) mm"""
    P = np.array(points, float)
    if len(P) > 2:
        ax.plot(P[:-1, 0], P[:-1, 1], color=color, lw=lw, ls=ls, solid_capstyle='butt', solid_joinstyle='miter')
    ax.annotate('', P[-1], P[-2], arrowprops=dict(arrowstyle='<|-|>' if both else '-|>', mutation_scale=5.5, color=color, lw=lw, ls=ls, shrinkA=0, shrinkB=0, joinstyle='miter'))
    if text:
        x, y = P[0] + (P[1] - P[0]) * at
        ax.text(x + dx, y + dy, text, ha=ha, va=va, size=6.5, color=color)


def save(fig, name):
    """输出矢量 PDF（文字可编辑）与 600 dpi PNG"""
    FIG.mkdir(exist_ok=True)
    fig.savefig(FIG / f'{name}.pdf')
    fig.savefig(FIG / f'{name}.png', dpi=600)
    plt.close(fig)
