"""演示程序：启动 MQTT 服务器、后端、ESP32 固件（在 QEMU 中运行）以及大棚和巡检小车的仿真，并打开网页端。

    python demo.py                  从当天 8:00 开始，每秒推进 1 个仿真分钟
    python demo.py --speed 3        仿真速度设为 3 倍，也可在网页端的仿真控制台中调整
    python demo.py --houses 2       两座大棚，各由一台 ESP32 控制
    python demo.py --summer         夏季工况
    python demo.py --phone          允许同一局域网内的手机访问
    python demo.py --board          1 号棚改用实物 ESP32 开发板，接线方法见 firmware/README.md

启动时载入此前一周的历史数据，由电脑端控制器（与 ESP32 使用同一份 C 代码）仿真生成，每日首次启动需额外约 30 s；
ESP32 加载其中的设定值和偏差估计后接续运行。每次演示的初始状态相同，仅账号、大棚资料和农事记录保留于 data 目录。
使用实物开发板时，启动过程中自动烧录固件和出厂配置；开发板经 Wi-Fi 连接本机，MQTT 启用密码认证。
运行期间的按键：r 使 1 号棚的 ESP32 掉电重启，m 断开或恢复 MQTT，q 退出。程序意外退出时自动重新启动，日志位于 logs 目录。
工具路径由 local.json 配置，格式见 local.example.json。
"""
import argparse
import ctypes
import hashlib
import json
import msvcrt
import os
import pickle
import re
import secrets
import socket
import struct
import subprocess
import sys
import time
import webbrowser
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / '.venv'
if __name__ == '__main__' and VENV.exists() and Path(sys.prefix) != VENV:
    try:
        sys.exit(subprocess.call([VENV / 'Scripts/python.exe', '-X', 'utf8', *sys.argv]))        # 依赖包安装于 .venv，改用其解释器运行
    except KeyboardInterrupt:
        sys.exit()
for folder in ('firmware', 'greenhouse'):
    sys.path.insert(0, str(ROOT / folder))
import esp                                                               # noqa: E402
import pc                                                                # noqa: E402
from plant import today                                                  # noqa: E402

LOGS, DATA, URL, SERVER = ROOT / 'logs', ROOT / 'data', 'http://127.0.0.1:8080', ROOT / 'server/target/release/greenhouse-server.exe'
START, AHEAD = 8 * 60, 60                                                # 演示从 8:00 开始。ESP32 启动后 45 min 内不作突变检测，因此提前 60 min 接管并快速推进
kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.CreateJobObjectW.restype = ctypes.c_void_p


def together():
    """创建作业对象并绑定子进程：主程序以任何方式退出（包括直接关闭窗口）时，子进程随之终止，不残留于后台"""
    job, limit = ctypes.c_void_p(kernel.CreateJobObjectW(None, None)), bytearray(144)
    struct.pack_into('<I', limit, 16, 0x2000)                            # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel.SetInformationJobObject(job, 9, (ctypes.c_char * 144).from_buffer(limit), 144)
    return job


class Program:
    def __init__(self, job, name, command, cwd=ROOT, env=None):
        self.job, self.name, self.command, self.cwd, self.env = job, name, command, cwd, env
        self.log, self.p, self.off, self.again = open(LOGS / f'{name}.log', 'wb'), None, False, 0.0

    def start(self):
        self.p, self.off = subprocess.Popen(self.command, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log, cwd=self.cwd, env=self.env), False
        kernel.AssignProcessToJobObject(self.job, ctypes.c_void_p(int(self.p._handle)))

    def stop(self):
        self.off = True
        self.p.kill()
        self.p.wait()

    def watch(self):
        """进程意外退出时重新启动，间隔不小于 3 s"""
        if not self.off and self.p.poll() is not None and time.monotonic() > self.again:
            print(f'{self.name} 意外退出（返回码 {self.p.returncode}），正在重新启动，原因见 logs/{self.name}.log')
            self.again = time.monotonic() + 3
            self.start()


def busy(port):
    """端口是否已有程序监听。排除本机临时端口恰为该端口时连接到自身的情况"""
    with socket.socket() as s:
        s.settimeout(0.2)
        return s.connect_ex(('127.0.0.1', port)) == 0 and s.getsockname() != s.getpeername()


def wait(what, seconds, why):
    end = time.monotonic() + seconds
    while not what():
        if time.monotonic() > end:
            sys.exit(why() if callable(why) else why)
        time.sleep(0.1)


def history(seed, summer):
    """生成此前一周的历史数据并缓存于 data 目录，返回缓存文件路径。同一天只计算一次，往日的缓存在启动时清除"""
    code = b''.join(p.read_bytes() for p in sorted([*(ROOT / 'greenhouse').glob('*.py'), *(ROOT / 'firmware/components').rglob('*.[ch]')]))
    path = DATA / f'history-{date.today()}-{seed}{"-summer" * summer}-{hashlib.sha256(code).hexdigest()[:8]}.pkl'
    if not path.exists():
        half = path.with_suffix('.half')                                 # 写入完成后再重命名，避免中途退出留下不完整的文件
        half.write_bytes(pickle.dumps(pc.history(seed, until=START - AHEAD, summer=summer, drift=pc.DRIFT)))
        half.replace(path)
    return path


def heard(ids, everyone, why):
    """等待每台 ESP32 接管控制并运行至演示的开始时刻。等待期间持续监视各程序，意外退出时重新启动"""
    import paho.mqtt.client as mqtt
    got, c = set(), mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if os.getenv('GH_MQTT_USER'):
        c.username_pw_set(os.environ['GH_MQTT_USER'], os.environ['GH_MQTT_PASSWORD'])
    c.on_message = lambda c, _, m: json.loads(m.payload)['t'] >= today() + START and got.add(m.topic.split('/')[1])
    c.connect('127.0.0.1', 1883)
    c.subscribe('greenhouse/+/state')
    c.loop_start()
    wait(lambda: [p.watch() for p in everyone] and got >= set(ids), 90, why)
    c.loop_stop()


def lock():
    """为 MQTT 生成随机密码，每次启动时更换。经环境变量提供给后端和仿真程序，并写入开发板的出厂配置"""
    user, password = 'greenhouse', secrets.token_hex(12)
    subprocess.run([Path(esp.SET['mosquitto']).with_name('mosquitto_passwd'), '-b', '-c', DATA / 'passwords', user, password], check=True, capture_output=True)
    os.environ |= dict(GH_MQTT_USER=user, GH_MQTT_PASSWORD=password)


def changed(kinds):
    """源码在编译后有改动的程序及其编译命令。固件比较源码内容，其余比较修改时间。kinds 为本次使用的固件：{编译目录: 编译命令}"""
    def newest(folder, *kinds):
        return max(p.stat().st_mtime for k in kinds for p in (ROOT / folder).glob(k))
    return [how for old, how in (
        *((not esp.current(work), how) for work, how in kinds.items()),
        (newest('server', 'src/*', 'Cargo.*') > SERVER.stat().st_mtime, '在 server 目录运行 cargo build --release'),
        (newest('web', 'src/**/*.*', 'public/*', '*.html', '*.json') > (ROOT / 'web/dist/index.html').stat().st_mtime,
         '运行 python web/apk.py' if (ROOT / 'web/dist/update.json').exists() else '在 web 目录运行 pnpm build')) if old]


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--speed', default='1', help='仿真速度，每秒推进的仿真分钟数')
    a.add_argument('--seed', type=int, default=7, help='随机种子，决定气象等随机条件')
    a.add_argument('--houses', type=int, default=1, choices=range(1, 5), help='大棚数量')
    a.add_argument('--summer', action='store_true', help='夏季工况')
    a.add_argument('--phone', action='store_true', help='允许同一局域网内的手机访问')
    a.add_argument('--board', nargs='*', metavar='串口', help='1 号棚改用实物 ESP32 开发板。可依次指定开发板和 USB 转 TTL 模块的串口，省略时自动识别')
    a.add_argument('--host', help='开发板访问本机时使用的地址，默认自动检测')
    a.add_argument('--no-browser', action='store_true', help='不自动打开网页端')
    a = a.parse_args()
    real = a.board is not None
    if real and len(a.board) not in (0, 2):
        sys.exit('--board 须依次指定开发板和 USB 转 TTL 模块两个串口，或全部省略')
    kinds = {esp.BOARD: 'python firmware/esp.py build --board'} if real else {}
    if a.houses > real:
        kinds[esp.WORK] = 'python firmware/esp.py build'
    for path, how in (*((work / 'build/greenhouse.bin', how) for work, how in kinds.items()), (SERVER, '在 server 目录运行 cargo build --release'),
                      (ROOT / 'web/dist/index.html', '在 web 目录运行 pnpm build')):
        if not path.exists():
            sys.exit(f'未找到 {path.name}，请先编译：{how}')
    ids = [str(k + 1) for k in range(a.houses)]
    for port, who in {1883: 'MQTT 服务器', 8080: '后端', **{5020 + k: 'ESP32' for k in range(real, a.houses)}}.items():
        if busy(port):
            sys.exit(f'{port} 端口已被占用，{who}无法启动。请关闭占用该端口的程序，例如尚未退出的演示')
    if old := changed(kinds):
        print('提示：以下程序的源码在编译后有改动，建议退出后重新编译：' + '；'.join(old))
    LOGS.mkdir(exist_ok=True)
    DATA.mkdir(exist_ok=True)
    for old in DATA.glob('history-*'):
        if not old.name.startswith(f'history-{date.today()}'):
            old.unlink()
    if real:
        host, *more = [a.host] if a.host else esp.lan() or sys.exit('未检测到局域网连接。开发板经 Wi-Fi 连接本机，请先将电脑接入网络，或用 --host 指定本机地址')
        net, (chip, rest) = esp.wifi(), (a.board[0], a.board[1:]) if a.board else esp.ports()
        if not rest:
            sys.exit(f'已找到开发板 {chip}，未找到 USB 转 TTL 模块。模块用于连接大棚仿真，接线方法见 firmware/README.md')
        if len(rest) > 1:
            sys.exit(f'检测到多个 USB 串口：开发板为 {chip}，其余为 {"、".join(rest)}。请用 --board {chip} 串口 指定 USB 转 TTL 模块')
        print(f'开发板 {chip}，USB 转 TTL 模块 {rest[0]}，Wi-Fi {net["ssid"]}，本机地址 {host}' + f'（另有 {"、".join(more)}，可用 --host 指定）' * bool(more))
    print('正在启动，约需十余秒；每日首次启动需生成历史数据，另需约 30 s')
    with ProcessPoolExecutor(a.houses) as pool:
        old = list(pool.map(history, range(a.seed, a.seed + a.houses), [a.summer] * a.houses))

    if real:
        lock()
        print('正在烧录开发板，固件有改动时约需 30 s')
        esp.burn(chip, esp.factory('1', host, 1883, **net), pickle.loads(old[0].read_bytes())['learned'], erase=True)
        print('烧录完成，等待开发板连接网络')
    job, env = together(), dict(os.environ, PYTHONUTF8='1')
    broker = Program(job, 'mosquitto', [esp.SET['mosquitto'], '-c', ROOT / 'deploy' / ('board.conf' if real else 'mosquitto.conf')], cwd=DATA)
    server = Program(job, 'server', [SERVER, '--address', '0.0.0.0' if a.phone or real else '127.0.0.1', '--data', DATA / 'greenhouse.db', '--web', ROOT / 'web/dist'])
    chips, houses = [], []
    for k, id in enumerate(ids):
        learned = pickle.loads(old[k].read_bytes())['learned']
        board = real and k == 0
        chips.append(Program(job, f'esp32-{id}', [sys.executable, '-u', ROOT / 'firmware/esp.py', 'monitor', '--port', chip] if board
                             else esp.command(id, 5020 + k, erase=True, learned=learned), env=env))
        houses.append(Program(job, f'plant-{id}', [sys.executable, '-u', ROOT / 'greenhouse/plant.py', '--id', id, '--serial', rest[0] if board else f'127.0.0.1:{5020 + k}',
                                                   '--speed', a.speed, '--ahead', str(AHEAD), '--resume', old[k]], env=env))
    (DATA / 'queue.db').unlink(missing_ok=True)                          # 上一次演示的 MQTT 会话
    broker.start()
    wait(lambda: busy(1883), 10, 'MQTT 服务器启动失败，请查看 logs/mosquitto.log')
    server.start()
    wait(lambda: busy(8080), 30, '后端启动失败，请查看 logs/server.log')
    everyone = [broker, server, *chips, *houses]
    for p in everyone[2:]:
        p.start()

    def late():
        """启动超时的说明。使用实物开发板时，附其日志中最近的 Wi-Fi 状态和最后几行"""
        why = 'ESP32 启动超时（90 s），请查看 logs 目录中 esp32 和 plant 的日志'
        if not real:
            return why
        log = [x for x in re.sub(r'\x1b\[[0-9;]*m', '', (LOGS / 'esp32-1.log').read_text(encoding='utf-8', errors='replace')).split('\n') if x.strip()]
        return (f'{why}。请依次检查：Wi-Fi 名称和密码（运行 python firmware/esp.py flash --wifi 重新输入）；电脑与开发板是否处于同一网络，本机地址 {host} 是否属于该网络'
                '（可用 --host 指定）；Windows 防火墙是否允许 mosquitto 接受连接；串口接线。\n开发板日志：\n' + '\n'.join(dict.fromkeys([x for x in log if ' wifi: ' in x][-1:] + log[-3:])))
    heard(ids, everyone, late)
    print(f'启动完成，网页端地址：{URL}')
    if a.phone:
        print('手机访问地址：' + (' 或 '.join(f'http://{x}:8080' for x in esp.lan()) or '未检测到局域网连接') + '。如 Windows 防火墙弹出提示，请选择允许访问')
    print('按键：r 使 1 号棚的 ESP32 掉电重启，m 断开或恢复 MQTT，q 退出')
    if not a.no_browser:
        webbrowser.open(URL)
    while True:
        for p in everyone:
            p.watch()
        key = msvcrt.getwch().lower() if msvcrt.kbhit() else ''
        if key == 'q':
            return print('已停止')
        if key == 'r' and real:
            chips[0].stop()
            chips[0].start()
            print('开发板已复位，重启期间设备保持原开度')
        elif key == 'r':
            chips[0].stop()
            print('ESP32 已断电，2 s 后重新上电，期间设备保持原开度')
            time.sleep(2)
            chips[0].start()
        if key == 'm':
            if broker.off:
                broker.start()
                print('MQTT 服务器已恢复')
            else:
                broker.stop()
                print('MQTT 服务器已断开，控制继续运行，网页端显示控制器离线。再次按 m 恢复')
        time.sleep(0.1)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('已停止')
