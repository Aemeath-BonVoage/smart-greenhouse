"""演示程序：启动 MQTT 服务器、后端、ESP32 固件（在 QEMU 中运行）以及大棚和巡检小车的仿真，并打开网页端。

    python demo.py                  从当天 8:00 开始，每秒推进 1 个仿真分钟
    python demo.py --speed 3        仿真速度设为 3 倍，也可在网页端的仿真控制台中调整
    python demo.py --houses 2       两座大棚，各由一台 ESP32 控制
    python demo.py --summer         夏季工况
    python demo.py --phone          允许同一局域网内的手机访问

启动时载入此前一周的历史数据，由电脑端控制器（与 ESP32 使用同一份 C 代码）仿真生成，每日首次启动需额外约 30 s；
ESP32 加载其中的设定值和偏差估计后接续运行。每次演示的初始状态相同，仅账号、大棚资料和农事记录保留于 data 目录。
运行期间的按键：r 使 1 号棚的 ESP32 掉电重启，m 断开或恢复 MQTT，q 退出。程序意外退出时自动重新启动，日志位于 logs 目录。
工具路径由 local.json 配置，格式见 local.example.json。
"""
import argparse
import ctypes
import hashlib
import msvcrt
import os
import pickle
import re
import socket
import struct
import subprocess
import sys
import time
import webbrowser
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from ipaddress import ip_address, ip_network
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

LOGS, DATA, URL, SERVER = ROOT / 'logs', ROOT / 'data', 'http://127.0.0.1:8080', ROOT / 'server/target/release/greenhouse-server.exe'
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
            sys.exit(why)
        time.sleep(0.1)


def history(seed, summer):
    """生成此前一周的历史数据并缓存于 data 目录，返回缓存文件路径。同一天只计算一次，往日的缓存在启动时清除"""
    code = b''.join(p.read_bytes() for p in sorted([*(ROOT / 'greenhouse').glob('*.py'), *(ROOT / 'firmware/components').rglob('*.[ch]')]))
    path = DATA / f'history-{date.today()}-{seed}{"-summer" * summer}-{hashlib.sha256(code).hexdigest()[:8]}.pkl'
    if not path.exists():
        half = path.with_suffix('.half')                                 # 写入完成后再重命名，避免中途退出留下不完整的文件
        half.write_bytes(pickle.dumps(pc.history(seed, summer=summer)))
        half.replace(path)
    return path


def heard(ids, everyone):
    """等待每台 ESP32 上报启动事件，表明其已读取传感器并接入网络。等待期间持续监视各程序，意外退出时重新启动"""
    import paho.mqtt.client as mqtt
    got, c = set(), mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.on_message = lambda c, _, m: b'"boot"' in m.payload and got.add(m.topic.split('/')[1])
    c.connect('127.0.0.1', 1883)
    c.subscribe('greenhouse/+/event')
    c.loop_start()
    wait(lambda: [p.watch() for p in everyone] and got >= set(ids), 90, 'ESP32 启动超时（90 s），请查看 logs 目录中 esp32 和 plant 的日志')
    c.loop_stop()


def lan():
    """返回本机的局域网地址，可能有多个。代理软件的虚拟网卡也会出现在默认路由中，因此仅保留内网地址"""
    inner = [ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')]
    routes = subprocess.run(['route', 'print', '-4', '0.0.0.0'], capture_output=True).stdout.decode(errors='ignore')
    for found in (re.findall(r'0\.0\.0\.0 +0\.0\.0\.0 +[\d.]+ +([\d.]+)', routes), socket.gethostbyname_ex(socket.gethostname())[2]):
        if usable := [x for x in found if any(ip_address(x) in n for n in inner)]:
            return usable
    return []


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--speed', default='1', help='仿真速度，每秒推进的仿真分钟数')
    a.add_argument('--seed', type=int, default=7, help='随机种子，决定气象等随机条件')
    a.add_argument('--houses', type=int, default=1, choices=range(1, 5), help='大棚数量')
    a.add_argument('--summer', action='store_true', help='夏季工况')
    a.add_argument('--phone', action='store_true', help='允许同一局域网内的手机访问')
    a.add_argument('--no-browser', action='store_true', help='不自动打开网页端')
    a = a.parse_args()
    for path, how in ((esp.WORK / 'build/greenhouse.bin', 'python firmware/esp.py build'), (SERVER, '在 server 目录运行 cargo build --release'),
                      (ROOT / 'web/dist/index.html', '在 web 目录运行 pnpm build')):
        if not path.exists():
            sys.exit(f'未找到 {path.name}，请先编译：{how}')
    ids = [str(k + 1) for k in range(a.houses)]
    for port, who in {1883: 'MQTT 服务器', 8080: '后端', **{5020 + k: 'ESP32' for k in range(a.houses)}}.items():
        if busy(port):
            sys.exit(f'{port} 端口已被占用，{who}无法启动。请关闭占用该端口的程序，例如尚未退出的演示')
    LOGS.mkdir(exist_ok=True)
    DATA.mkdir(exist_ok=True)
    for old in DATA.glob('history-*'):
        if not old.name.startswith(f'history-{date.today()}'):
            old.unlink()
    print('正在启动，约需十余秒；每日首次启动需生成历史数据，另需约 30 s')
    with ProcessPoolExecutor(a.houses) as pool:
        old = list(pool.map(history, range(a.seed, a.seed + a.houses), [a.summer] * a.houses))

    job, env = together(), dict(os.environ, PYTHONUTF8='1')
    broker = Program(job, 'mosquitto', [esp.SET['mosquitto'], '-c', ROOT / 'deploy/mosquitto.conf'])
    server = Program(job, 'server', [SERVER, '--address', '0.0.0.0' if a.phone else '127.0.0.1', '--data', DATA / 'greenhouse.db', '--web', ROOT / 'web/dist'])
    chips, houses = [], []
    for k, id in enumerate(ids):
        learned = pickle.loads(old[k].read_bytes())['learned']
        chips.append(Program(job, f'esp32-{id}', esp.command(id, 5020 + k, erase=True, learned=learned)))
        houses.append(Program(job, f'plant-{id}', [sys.executable, '-u', ROOT / 'greenhouse/plant.py', '--id', id, '--serial', f'127.0.0.1:{5020 + k}',
                                                   '--speed', a.speed, '--resume', old[k]], env=env))
    broker.start()
    wait(lambda: busy(1883), 10, 'MQTT 服务器启动失败，请查看 logs/mosquitto.log')
    server.start()
    wait(lambda: busy(8080), 30, '后端启动失败，请查看 logs/server.log')
    everyone = [broker, server, *chips, *houses]
    for p in everyone[2:]:
        p.start()
    heard(ids, everyone)
    print(f'启动完成，网页端地址：{URL}')
    if a.phone:
        print('手机访问地址：' + (' 或 '.join(f'http://{x}:8080' for x in lan()) or '未检测到局域网连接') + '。如 Windows 防火墙弹出提示，请选择允许访问')
    print('按键：r 使 1 号棚的 ESP32 掉电重启，m 断开或恢复 MQTT，q 退出')
    if not a.no_browser:
        webbrowser.open(URL)
    while True:
        for p in everyone:
            p.watch()
        key = msvcrt.getwch().lower() if msvcrt.kbhit() else ''
        if key == 'q':
            return print('已停止')
        if key == 'r':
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
