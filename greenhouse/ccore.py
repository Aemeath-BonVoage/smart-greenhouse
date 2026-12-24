"""把 ESP32 用的 C 控制程序在电脑上编译成动态库，从 Python 里调用，用来和 Python 版比较。

    lib()                 编译并载入，源文件没变就不重新编译
    Say                   接住 C 程序发出来的消息
    shadow(...)           同一段数据分别喂给 Python 版和 C 版，返回每一步的差别
    CControl、CCar        让 C 版真正去控制大棚：run(seeds, control=CControl, fix=CCar)
"""
import ctypes as ct
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
import numpy as np
from params import *
from house import hs
from controller import Controller
from car import Car, JointCar
from sim import run

FW = Path(__file__).resolve().parents[1] / 'firmware'
CORE = FW / 'components/gh_core'
EXPORT = ('host_sizes host_step gh_ctrl_init gh_check_init gh_ctrl_step gh_check_step gh_check_fix gh_hs gh_ppm gh_sane gh_plan_wrong gh_plan_use '
          'gh_ctrl_save gh_ctrl_load gh_check_save gh_check_load '
          'mb_crc16 mb_read mb_write mb_parse_read mb_parse_write '
          'gh_minute_of gh_tell_state gh_tell_events gh_tell_boot gh_tell_update gh_do_command gh_read_result').split()
VCVARS = Path(r'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat')

# 和 gh_core.h 里的结构体一一对应，全是 4 字节的数，中间没有空隙
z4 = (Z,)
SAMPLE = np.dtype([('t', 'u4'), ('To', 'f4'), ('RHo', 'f4'), ('G', 'f4'),
                   ('zone', [('T', 'f4'), ('RH', 'f4'), ('CO2', 'f4'), ('soil', 'f4')], z4), ('ok', 'u4'), ('heard', 'u4')])
RESULT = np.dtype([('id', 'u4'), ('zone', 'u4'), ('from', 'u4'), ('to', 'u4'), ('RH', 'f4'), ('CO2', 'f4')])
EVENTS = np.dtype([('doubt', 'u4'), ('jump', 'f4', z4), ('go', 'i4'), ('checked', 'i4'), ('rh', 'f4'), ('co2', 'f4'),
                   ('before', 'f4'), ('after', 'f4'), ('late', 'i4')])
SLOT = np.dtype([('from', 'u4'), ('T', 'f4'), ('RH', 'f4')])
CTRL = np.dtype([('plan', SLOT, 6), ('slots', 'u4'), ('T_set', 'f4'), ('RH_set', 'f4'), ('I', 'f4', (Z, 3)), ('light', 'f4', z4), ('u', 'f4', (Z, 8)),
                 ('manual', 'f4', (Z, 8)), ('until', 'u4', (Z, 8)), ('guard', 'i4', z4), ('blind', 'u4', z4), ('t', 'u4'), ('started', 'u4')])
CHECK = np.dtype([('b', 'f4', z4), ('bc', 'f4', z4), ('C', 'f4', (Z, 4, 4)), ('P', 'f4', z4), ('coef', 'f4', (Z, 3)), ('H', 'f4', z4), ('S', 'f4', (Z, 3)),
                  ('mean', 'f4', z4), ('var', 'f4', z4), ('usual', 'f4', z4), ('seen', 'u4', z4),
                  ('resid', 'f4', (15, Z)), ('good', 'u4', z4), ('hy', 'f4', (32, Z)), ('hc', 'f4', (32, Z)),
                  ('ht', 'u4', 32), ('hok', 'u4', 32), ('quiet', 'u4', z4), ('age', 'u4'), ('t', 'u4'), ('started', 'u4'), ('asked', 'u4'),
                  ('th', 'f4'), ('x', 'f4'), ('goal', 'i4'), ('goal_t', 'u4'), ('goal_id', 'u4'), ('hold_t', 'u4')])
GFIX = np.dtype([('t', 'u4'), ('b', 'f4', z4), ('bc', 'f4', z4), ('sd', 'f4', z4), ('doubt', 'u4')])
CTRL_SAVED = np.dtype([('version', 'u4'), ('t', 'u4'), ('slots', 'u4'), ('plan', SLOT, 6), ('until', 'u4', (Z, 8)), ('light', 'f4', z4), ('manual', 'f4', (Z, 8)),
                       ('I', 'f4', (Z, 3))])
CHECK_SAVED = np.dtype([('version', 'u4'), ('t', 'u4'), ('seen', 'u4', z4), ('b', 'f4', z4), ('bc', 'f4', z4), ('coef', 'f4', (Z, 3)), ('P', 'f4', z4),
                        ('C', 'f4', (Z, 4, 4)), ('mean', 'f4', z4), ('var', 'f4', z4), ('usual', 'f4', z4)])
MINUTE = np.dtype([('s', SAMPLE), ('f', GFIX), ('plan', SLOT, 6), ('slots', 'u4'), ('lost', 'u4'), ('T_set', 'f4'), ('RH_set', 'f4'), ('light', 'f4', z4),
                   ('u', 'f4', (Z, 8)), ('manual', 'u1', z4), ('guard', 'u1', z4), ('left', 'u2', (Z, 8))])


class Ask(ct.Structure):
    _fields_ = [('zones', ct.c_uint32), ('update', ct.c_bool), ('port', ct.c_uint32), ('file', ct.c_char * 64), ('to', ct.c_char * 32),
                ('version', ct.c_char_p), ('busy', ct.c_bool)]


def compile_core():
    """返回动态库的路径。Windows 上用 Visual Studio 的 cl，其他系统用 gcc 或 clang"""
    src = sorted(CORE.glob('*.c')) + [FW / 'host/host.c']
    key = hashlib.sha256(b''.join(p.read_bytes() for p in src + sorted((CORE / 'include').glob('*.h')))).hexdigest()[:12]
    gcc = shutil.which('gcc') or shutil.which('clang')
    out = Path(tempfile.gettempdir()) / f'gh_core_{key}{".so" if gcc else ".dll"}'
    if out.exists():
        return out
    inc, files = CORE / 'include', ' '.join(f'"{p}"' for p in src)
    with tempfile.TemporaryDirectory() as tmp:
        if gcc:
            cmd = f'"{gcc}" -std=c99 -O2 -Wall -Wextra -shared -fPIC -I"{inc}" {files} -o "{tmp}/core" -lm'
        elif VCVARS.exists():
            cmd = (f'"{VCVARS}" >nul && cl /nologo /O2 /W4 /utf-8 /std:c11 /LD /I"{inc}" {files} /Fe:core.dll /link '
                   + ' '.join(f'/EXPORT:{f}' for f in EXPORT))
        else:
            raise RuntimeError('没有 C 编译器')
        r = subprocess.run(cmd, cwd=tmp, shell=True, capture_output=True)
        log = (r.stdout + r.stderr).decode('mbcs' if not gcc else 'utf-8', 'replace')
        if r.returncode:
            raise RuntimeError(log)
        if 'warning' in log:
            print(log)
        part = out.with_suffix(f'.{os.getpid()}')
        shutil.copy(Path(tmp) / ('core' if gcc else 'core.dll'), part)
    try:
        part.rename(out)
    except OSError:                                                       # 别的进程同时也在编译，先放好了
        part.unlink()
    return out


_lib = None


def lib():
    global _lib
    if _lib is None:
        _lib = ct.CDLL(str(compile_core()))
        for f in ('gh_hs', 'gh_ppm'):
            getattr(_lib, f).restype = ct.c_float
        _lib.gh_hs.argtypes, _lib.gh_ppm.argtypes = [ct.c_float], [ct.c_float, ct.c_float]
        for f in ('mb_read', 'mb_write'):
            getattr(_lib, f).restype = ct.c_size_t
        _lib.mb_crc16.restype = ct.c_uint16
        _lib.gh_plan_wrong.restype = ct.c_char_p
        for f in ('gh_ctrl_load', 'gh_check_load', 'gh_read_result', 'gh_sane'):
            getattr(_lib, f).restype = ct.c_bool
        n = np.zeros(10, 'u4')
        _lib.host_sizes(ptr(n))
        want = [d.itemsize for d in (SAMPLE, RESULT, EVENTS, CTRL, CHECK, GFIX, CTRL_SAVED, CHECK_SAVED, MINUTE)] + [ct.sizeof(Ask)]
        assert n.tolist() == want, f'结构体大小对不上：C {n.tolist()}，Python {want}'
    return _lib


def ptr(a):
    return a.ctypes.data_as(ct.c_void_p)


class Say:
    """传给 gh_tell_* 当“发送”用的函数，消息攒在 out 里：[(主题, 内容)…]"""
    def __init__(self):
        self.out = []
        self.f = ct.CFUNCTYPE(None, ct.c_void_p, ct.c_char_p, ct.c_char_p)(lambda _, topic, text: self.out.append((topic.decode(), json.loads(text))))

    def take(self):
        out, self.out = self.out, []
        return out


class Core:
    """S 套互相独立的 C 控制器"""
    def __init__(self, S):
        self.S, self.ctrl, self.check = S, np.zeros(S, CTRL), np.zeros(S, CHECK)
        self.s, self.r, self.has, self.e = np.zeros(S, SAMPLE), np.zeros(S, RESULT), np.zeros(S, 'u4'), np.zeros(S, EVENTS)
        for k in range(S):
            lib().gh_ctrl_init(ptr(self.ctrl[k:k + 1]))
            lib().gh_check_init(ptr(self.check[k:k + 1]))
        self.hist, self.waiting = np.zeros((3, 2, S, Z)), []

    def step(self, i, yT, y, yC, soil, G, To, Ho, digits=False):
        """算一分钟，返回开度。digits=True 时把读数按 Modbus 寄存器的精度取整，和真正走总线时一样"""
        def cut(x, k):
            return np.round(x * k) / k if digits else x
        s, To, Ho = self.s, np.ravel(To), np.ravel(Ho)
        s['t'], s['ok'], s['heard'], s['To'], s['RHo'], s['G'] = i, 15, 15, cut(To, 100), cut(100 * Ho / hs(To), 100), cut(np.ravel(G), 10)
        q = s['zone']
        q['T'], q['RH'], q['CO2'], q['soil'] = cut(yT, 100), cut(y, 100), cut(yC, 10), cut(soil, 100)
        self.hist[i % 3] = q['RH'], q['CO2']
        for k, z, m in self.waiting:                                      # C 版要的是小车自己测的值，从差值折算回去
            rh, co2 = self.hist[:, :, k, z].mean(0) - m
            self.has[k], self.r[k] = 1, (self.check['goal_id'][k], z, i - 2, i, rh, co2)
        lib().host_step(self.S, ptr(self.ctrl), ptr(self.check), ptr(s), ptr(self.r), ptr(self.has), ptr(self.e))
        self.has[:], self.waiting = 0, []
        return self.ctrl['u']

    def result(self, k, z, m):
        """小车测完：最近 3 分钟里，固定传感器比小车多读 m = (湿度，CO2)"""
        self.waiting.append((k, z, m))


def shadow(seeds, digits=False, **kw):
    """Python 版照常控制大棚，C 版在旁边从同样的状态出发，用同样的读数算一遍，逐步比较。返回差别：

    u 是 8 种设备开度的最大差，big 是相差超过 1% 的次数，n 是一共比了多少次；b、bc 是湿度、CO2 读偏估计的最大差；
    trips 是派车次数，go、alarm 是派车决定、报警不一样的次数，早一分钟或晚一分钟也算一次。
    """
    S = len(seeds)
    box = dict(core=Core(S))
    gap = dict(u=np.zeros(8), big=np.zeros(8, int), n=0, b=0.0, bc=0.0, trips=0, go=0, alarm=0)

    class SpyCar(JointCar):
        def step(self, i, diff, noise, alarm, jump, model):
            box['car'], self.alarm, self.sent = self, alarm, np.full(S, -1)
            super().step(i, diff, noise, alarm, jump, model)

        def learn(self, k, z, m, model):
            super().learn(k, z, m, model)
            box['core'].result(k, z, m)

        def go(self, i):
            before = self.goal.copy()
            super().go(i)
            new = (self.goal >= 0) & (before < 0)
            self.sent[new] = self.goal[new]

    class SpyControl(Controller):
        def step(self, i, T, RH, C, soil, G, To, Ho):
            u = super().step(i, T, RH, C, soil, G, To, Ho)
            car, core = box['car'], box['core']
            cu = core.step(i, T, RH + car.b[0], C + car.b[1], soil, G, To, Ho, digits).astype(float)
            pu, k = np.stack([np.broadcast_to(u[d], cu.shape[:2]) for d in DEV], -1), core.check
            d = np.abs(cu - pu)
            gap['u'], gap['big'], gap['n'] = np.maximum(gap['u'], d.max((0, 1))), gap['big'] + (d > 0.01).sum((0, 1)), gap['n'] + S * Z
            gap['b'], gap['bc'] = max(gap['b'], np.abs(k['b'] - car.b[0]).max()), max(gap['bc'], np.abs(k['bc'] - car.b[1]).max())
            gap['trips'] += int((car.sent >= 0).sum())
            gap['go'] += int((np.maximum(core.e['go'], -1) != car.sent).sum())
            gap['alarm'] += int(((core.e['doubt'][:, None] >> np.arange(Z) & 1) != car.alarm).sum())
            # 大棚只有一座，小车只有一辆：下一步开始前，设备、积分和小车都以 Python 版的为准
            core.ctrl['u'], core.ctrl['light'], core.ctrl['I'] = pu, self.light, np.stack([p.I for p in self.pi], -1)
            new = car.sent >= 0
            k['goal'], k['x'] = car.goal, car.x
            k['goal_t'][new] = k['goal_id'][new] = i
            return u

    run(seeds, control=SpyControl, fix=SpyCar, **kw)
    return gap


_last = None                                                             # 最近建的 CControl，CCar 靠它找到自己的控制器


class CControl(Controller):
    """由 C 版控制大棚。读数按 Modbus 寄存器的精度取整，核对也由 C 版做，要和 CCar 一起用"""
    def __init__(self, shape, **kw):
        global _last
        super().__init__(shape, **kw)
        self.core, self.car, _last = Core(shape[0]), None, self
        for k, v in zip(('T', 'RH'), self.target):
            self.core.ctrl['plan'][k][:, 0] = v

    def step(self, i, T, RH, C, soil, G, To, Ho):
        car, core = self.car, self.core
        u = core.step(i, T, RH + car.b[0], C + car.b[1], soil, G, To, Ho, digits=True).astype(float)
        car.drive(i, core.e['go'])
        car.b = np.stack([core.check['b'], core.check['bc']]).astype(float)
        self.light = core.ctrl['light'].astype(float)
        return {d: u[..., j] for j, d in enumerate(DEV)}


class CCar(Car):
    """听 C 版指挥的小车：只管走和测，去哪里由 C 版定"""
    def __init__(self, shape, own, **kw):
        super().__init__(shape, own)
        _last.car = self
        if 'th' in kw:
            _last.core.check['th'] = kw['th']

    def step(self, i, diff, noise, alarm, jump, model):
        for k in np.nonzero((self.goal >= 0) & (self.done == i))[0]:
            z = self.goal[k]
            _last.core.result(k, z, diff[:, :, k, z].mean(0) - self.own[k] - noise[:, k, z])
            self.goal[k] = -1

    def drive(self, i, go):
        for k in np.nonzero(go != -1)[0]:
            z = go[k]
            x = ZONE_X[z] if z >= 0 else 0.0
            d = abs(x - self.x[k])
            self.dist[k], self.x[k] = self.dist[k] + d, x
            if z >= 0:
                self.goal[k] = z
                self.done[k] = i + max(1, int(np.ceil(d / CAR_SPEED / 60))) + EXTRA_MIN + STOP_MIN
                self.visits[k] += 1


def job(a):
    return shadow(a[1], a[2], **a[3])


if __name__ == '__main__':
    from multiprocessing import Pool
    lib()                                                                 # 先编译好，免得几个进程一起编译
    jobs = [(name, seeds, digits, kw) for name, kw in (('冬天', {}), ('夏天', dict(summer=True, days=8)))
            for digits in (False, True) for seeds in ([100, 101], [102, 103])]
    with Pool(4) as p:
        for (name, seeds, digits, _), g in zip(jobs, p.imap(job, jobs)):
            print(f"{name} {seeds} {'按寄存器取整' if digits else '不取整'}：开度最大差 {g['u'].max():.4f}（{DEV[int(g['u'].argmax())]}），"
                  f"{g['n']} 次里相差超过 1% 的 {g['big'].max()} 次；读偏最大差 {g['b']:.5f} %RH；"
                  f"派车 {g['trips']} 次，决定不一样的 {g['go']} 次；报警不一样 {g['alarm']} 次")
