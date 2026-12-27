"""后端稳定性测试：使用实际的 Mosquitto 和后端程序，注入连接断开、强制终止、异常数据和大流量等故障。

先在 server 目录运行 cargo build --release，再运行：python -m pytest tests/test_server.py -q
使用独立端口和临时数据库，不影响正在运行的系统。
"""
import base64
import hashlib
import json
import os
import random
import secrets
import signal
import socket
import sqlite3
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import paho.mqtt.client as mqtt
import pytest

ROOT = Path(__file__).resolve().parents[1]
SET = json.loads((ROOT / 'local.json').read_text(encoding='utf-8'))
SERVER = str(ROOT / 'server/target/release/greenhouse-server.exe')
REAL = os.getenv('GH_TEST_BOARD', '').split()                            # 在实物开发板上测试时的两个串口，见 test_esp32.py
if REAL:                                                                 # 开发板经局域网接入，因此启用密码认证
    os.environ |= dict(GH_MQTT_USER='greenhouse', GH_MQTT_PASSWORD=secrets.token_hex(8))
T = 20_811 * 1440                                                        # 2026-12-24 00:00
ZONE = dict(T=16.12, RH=83.7, CO2=812, soil=75.2, RHfix=84.9, CO2fix=790, sd=0.6, light=8.2, doubt=0, lost=0, guard=0,
            u=[0.42, 0.1, 0, 0.2, 0, 0, 1, 0], manual=2, left=[0, 30, 0, 0, 0, 0, 0, 0])
ON = dict(esp32=True, car=True, sim=True)


def state(t, **zone):
    """T 之后第 t 分钟的正常 state 消息；zone 用于覆盖 1 区的字段"""
    return dict(t=T + t, set=dict(T=16.1, RH=84.0), plan=[[0, 16.1, 84]], out=dict(T=3.2, RH=78.0, G=120.0), zones=[ZONE | zone] + [ZONE] * 3)


def until(what, seconds=20):
    """等待 what() 成立，返回其值"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r = what()
        if r:
            return r
        time.sleep(0.05)
    raise AssertionError(f'{seconds} 秒内未满足等待条件')


def refused(port):
    """端口是否无程序监听。排除本机临时端口恰为该端口时连接到自身的情况"""
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(('127.0.0.1', port)) != 0 or s.getsockname() == s.getpeername()


def free():
    """返回一个空闲端口"""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Rig:
    """独立的 Mosquitto 和后端实例，可单独终止其中之一。more 为后端的附加参数；real 表示使用局域网部署配置，启用密码认证；
    keep 表示测试程序采用持久会话，MQTT 服务器重启后不遗漏消息"""
    def __init__(self, folder, port=18830, http=18081, more=(), real=False, keep=False):
        self.folder, self.port, self.http, self.more, self.token, self.jobs = folder, port, http, more, None, {}
        self.conf, self.at = folder / 'mosquitto.conf', '0.0.0.0' if REAL else '127.0.0.1'
        self.conf.write_text(f'listener {port} 127.0.0.1\nallow_anonymous true\npersistence {str(keep).lower()}\nautosave_interval 1\nmax_queued_messages 0\n', encoding='utf-8')
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='rig', clean_session=not keep)
        if real or REAL:
            conf = (ROOT / 'deploy/real.conf').read_text(encoding='utf-8').replace('listener 1883\n', f'listener {port} {self.at}\n')
            self.conf.write_text(conf.replace('autosave_interval 60\n', 'autosave_interval 1\n'), encoding='utf-8')       # 仿真时间加速，会话的保存间隔相应缩短
            user, password = os.environ['GH_MQTT_USER'], os.environ['GH_MQTT_PASSWORD']
            subprocess.run([Path(SET['mosquitto']).with_name('mosquitto_passwd'), '-b', '-c', str(folder / 'passwords'), user, password], check=True, capture_output=True)
            self.c.username_pw_set(user, password)
        self.c.reconnect_delay_set(1, 1)
        self.c.max_queued_messages_set(0)

    def broker(self):
        self.start('broker', [SET['mosquitto'], '-c', str(self.conf)], self.port)

    def server(self, **env):
        # 使用独立进程组，以便单独向其发送 Ctrl+Break
        self.start('server', [SERVER, '--address', self.at, '--port', str(self.http), '--mqtt', f'127.0.0.1:{self.port}', '--data', str(self.folder / 'server.db'), *self.more],
                   self.http, env=os.environ | env, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)

    def open(self):
        """启动全部程序，并创建一个账号；中途失败时终止已启动的程序"""
        try:
            self.broker()
            self.c.connect('127.0.0.1', self.port, 5)
            self.c.loop_start()
            self.server()
            self.token = self.call('setup', dict(name='test', password=base64.b64encode(os.urandom(9)).decode()), token=False)[1]['token']
        except BaseException:
            self.close()
            raise

    def close(self):
        self.c.loop_stop()
        for name in list(self.jobs):
            self.kill(name)

    def start(self, name, command, port, **how):
        assert refused(port), f'{port} 端口已被占用'
        with open(self.folder / f'{name}.log', 'ab') as log:
            self.jobs[name] = subprocess.Popen(command, stdout=log, stderr=log, cwd=self.folder, **how)
        until(lambda: not refused(port), 40)

    def kill(self, name):
        """强制终止进程，不执行退出清理，模拟掉电"""
        job = self.jobs.pop(name)
        job.kill()
        job.wait()

    def ask(self, path, body=None, token=True):
        """返回原始响应：状态码、响应头、内容"""
        q = urllib.request.Request(f'http://127.0.0.1:{self.http}{path}', body, {'Content-Type': 'application/json'})
        if token:
            q.add_header('Authorization', f'Bearer {self.token}')
        try:
            with urllib.request.urlopen(q, timeout=20) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def call(self, path, body=None, token=True):
        code, _, text = self.ask(f'/api/{path}', None if body is None else json.dumps(body).encode(), token)
        return code, json.loads(text or b'null')

    def get(self, path):
        code, r = self.call(path)
        assert code == 200, (path, code, r)
        return r

    def send(self, topic, data, qos=1, retain=False, house='1'):
        self.c.publish(f'greenhouse/{house}/{topic}', data if isinstance(data, (bytes, str)) else json.dumps(data), qos, retain)

    def hello(self):
        """模拟控制器、巡检小车和大棚仿真均在线"""
        until(lambda: self.c.is_connected())
        for who in ON:
            self.send(f'online/{who}', '1', retain=True)
        until(lambda: self.get('state')['online'] == ON)

    def last(self):
        """最新一条 state 相对 T 的分钟数，无数据时为 -1"""
        s = self.get('state')['state']
        return s['t'] - T if s else -1

    def times(self, a, b, zone=1):
        return [t - T for t in self.get(f'history?zone={zone}&from={T + a}&to={T + b}')['t']]

    def log(self):
        return (self.folder / 'server.log').read_text(encoding='utf-8', errors='replace')


class Robot:
    """模拟群机器人，记录收到的消息"""
    def __init__(self):
        got = self.got = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(json.loads(self.rfile.read(int(self.headers['Content-Length'])))['text']['content'])
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"errcode": 0, "errmsg": "ok"}')

            def log_message(self, *_):
                pass
        self.web = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.web.server_port
        threading.Thread(target=self.web.serve_forever, daemon=True).start()


class Page:
    """最小化的 WebSocket 客户端，仅接收文本消息"""
    def __init__(self, port, token, house='1', buffer=None):
        self.s, self.buf = socket.socket(), b''
        if buffer:
            self.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
        self.s.connect(('127.0.0.1', port))
        self.s.settimeout(5)
        self.s.sendall(f'GET /ws/state HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                       f'Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n'.encode())
        while b'\r\n\r\n' not in self.buf:
            self.more()
        head, self.buf = self.buf.split(b'\r\n\r\n', 1)
        assert b' 101 ' in head.split(b'\r\n')[0]
        body, mask = json.dumps(dict(token=token, house=house)).encode(), os.urandom(4)
        self.s.sendall(bytes([0x81, 0x80 | len(body)]) + mask + bytes(x ^ mask[i % 4] for i, x in enumerate(body)))
        assert self.next() == dict(topic='hello')

    def more(self):
        data = self.s.recv(65536)
        if not data:
            raise ConnectionError
        self.buf += data

    def next(self):
        """返回下一条消息；对端关闭连接时返回关闭码"""
        while True:
            if len(self.buf) >= 2:
                n, at = self.buf[1] & 0x7F, 2
                if n == 126 and len(self.buf) >= 4:
                    n, at = struct.unpack('>H', self.buf[2:4])[0], 4
                elif n == 127 and len(self.buf) >= 10:
                    n, at = struct.unpack('>Q', self.buf[2:10])[0], 10
                if n < 126 or at > 2:
                    if len(self.buf) >= at + n:
                        kind, body, self.buf = self.buf[0] & 15, self.buf[at:at + n], self.buf[at + n:]
                        m = json.loads(body) if kind == 1 else struct.unpack('>H', body[:2])[0]
                        if m != dict(topic='beat'):                      # 忽略心跳
                            return m
                        continue
            self.more()


@pytest.fixture(scope='module')
def rig(tmp_path_factory):
    robot = Robot()
    r = Rig(tmp_path_factory.mktemp('server'), more=('--test-robot', str(robot.port)))
    r.robot = robot
    r.open()
    r.hello()
    r.send('state', state(0), house='bei-2')
    until(lambda: len(r.get('houses')) == 2)
    yield r
    r.close()


@pytest.fixture(scope='module', autouse=True)
def lonely(tmp_path_factory):
    """另一套实例，控制器发送一条消息后不再上线。最先启动、最后检查，无需专门等待一分钟"""
    r = Rig(tmp_path_factory.mktemp('lonely'), free(), free())
    r.open()
    until(lambda: r.c.is_connected())
    r.send('state', state(0))
    until(lambda: r.last() == 0)
    r.began = time.monotonic()
    yield r
    r.close()


def test_broker_down_and_back(rig):
    """MQTT 服务器断开：后端立即检测到，指令下发直接返回失败；恢复后自动重连，页面无需刷新"""
    page = Page(rig.http, rig.token)
    rig.send('state', state(100))
    until(lambda: rig.last() == 100)
    rig.kill('broker')
    until(lambda: rig.get('state')['online'] == dict.fromkeys(ON, False), 5)
    assert rig.get('health')['mqtt'] is False
    assert rig.call('commands', dict(type='auto'))[0] == 503
    assert rig.times(0, 200) == [100]                                    # 断开期间仍可查询
    time.sleep(3)
    rig.broker()
    rig.hello()
    rig.send('state', state(101))
    until(lambda: rig.last() == 101)
    seen = []
    until(lambda: seen.append(page.next()) or seen[-1]['topic'] == 'state' and seen[-1]['data']['t'] == T + 101)
    assert rig.call('commands', dict(type='auto'))[0] == 200
    assert rig.log().count('MQTT 连接失败') <= 2                   # 每秒重试一次，但不重复写日志


def test_killed_and_restarted(rig):
    """写入数据时强制终止后端：重启后数据完整，无需重新登录，继续记录；进行中的报警保持，不重复触发"""
    for t in range(200, 500):
        rig.send('state', state(t, lost=int(t >= 450)))
    rig.send('event', dict(t=T + 450, type='lost', zone=1))
    until(lambda: rig.last() == 499 and rig.get('events'))
    alarms = rig.get('alarms')
    assert [a['kind'] for a in alarms] == ['lost'] and alarms[0]['t'] == T + 450
    for t in range(500, 1500):
        rig.send('state', state(t, lost=1))
    until(lambda: rig.last() > 600)
    rig.kill('server')
    rig.server()
    rig.hello()                                                          # 令牌仍然有效
    until(lambda: rig.last() == 1499)                                    # 终止时尚未写入的消息由 MQTT 服务器重新投递
    assert rig.times(200, 1499, zone=3) == list(range(200, 1500))
    assert rig.get('alarms') == alarms and len(rig.get('events')) == 1
    for t in range(1500, 1510):
        rig.send('state', state(t))
    until(lambda: rig.get('alarms')[0]['end'] == T + 1505)


def test_messages_wait(rig):
    """后端停止期间，控制器发送的消息由 MQTT 服务器保留，后端启动后补收"""
    rig.kill('server')
    for t in range(1510, 1810):
        rig.send('state', state(t))
    rig.send('event', dict(t=T + 1700, type='boot', reason='power'))
    time.sleep(0.5)
    rig.server()
    until(lambda: rig.last() == 1809 and rig.get('state')['online'] == ON)
    assert rig.times(1510, 1809) == list(range(1510, 1810)) and rig.get('events')[0]['type'] == 'boot'


def test_garbage(rig):
    """乱码、空内容、1 MB 消息和数千层嵌套均不影响后续消息的处理"""
    r = random.Random(1)
    good = json.dumps(state(1810))
    for i in range(400):
        text = bytearray(good, 'utf-8')
        for _ in range(r.randrange(1, 6)):
            text[r.randrange(len(text))] = r.randrange(256)
        rig.send(r.choice(['truth', 'event', 'car/state', 'info']), bytes(text), house=r.choice(['1', 'bei-2', 'x' * 30, 'A B']))
    for bad in (b'', b'\x00' * 100, b'[' * 5000, b'{' * 5000, os.urandom(1_000_000), b'"' + b'a' * 1_000_000 + b'"'):
        for topic in ('state', 'past', 'truth', 'event', 'info', 'car/state', 'online/x', 'x/y/z'):
            rig.send(topic, bad)
    rig.send('state', state(1810))
    until(lambda: rig.last() == 1810)
    assert len(rig.get('houses')) == 2 and rig.jobs['server'].poll() is None
    assert '发生异常' not in rig.log() and len(rig.log()) < 100_000          # 异常消息数量再多，日志大小仍受限制


def test_fast_and_slow_client(rig):
    """每秒数千条消息时无丢失；个别客户端接收过慢时，其他页面正常接收，后端持续运行"""
    n, pages, slow = 3000, [Page(rig.http, rig.token) for _ in range(5)], Page(rig.http, rig.token, buffer=4096)
    start, want = time.monotonic(), list(range(2001, 2001 + n))

    def read(p):
        got = []
        while not got or got[-1] < want[-1]:
            m = p.next()
            if m['topic'] == 'state':
                got.append(m['data']['t'] - T)
        return got
    with ThreadPoolExecutor(5) as pool:
        all_got = [pool.submit(read, p) for p in pages]
        for t in want:
            rig.send('state', state(t))
        for g in all_got:
            assert g.result() == want
    used = time.monotonic() - start
    print(f'{n} 条消息，5 个页面全部收齐，耗时 {used:.1f} 秒，每秒 {n / used:.0f} 条')
    assert used < 40
    assert sum((rig.times(a, a + 999, zone=4) for a in range(2001, 2001 + n, 1000)), []) == want
    with pytest.raises((ConnectionError, TypeError)):                    # 该客户端始终不接收，后端等待 5 s 后断开连接，避免消息积压
        time.sleep(max(0, 6 - used))
        while True:
            assert slow.next()['topic']


def test_flood(rig):
    """积压的 1.2 万条消息一次性到达，测量每秒写入条数"""
    n = 12_000
    rig.kill('server')
    for t in range(5001, 5001 + n):
        rig.send('past', state(t))
    rig.send('state', state(5001 + n))
    until(lambda: not rig.c._out_messages, 60)                            # 已全部送达 MQTT 服务器
    start = time.monotonic()
    rig.server()
    until(lambda: rig.last() == 5001 + n, 60)
    used = time.monotonic() - start
    print(f'{n} 条消息，从后端启动到写入完成耗时 {used:.1f} 秒，每秒 {n / used:.0f} 条')
    assert sum((rig.times(a, a + 999) for a in range(5001, 5001 + n, 1000)), []) == list(range(5001, 5001 + n))


def test_many_requests(rig):
    """30 个线程并发查询，请求全部成功，最长响应时间小于 3 s"""
    day = T // 1440
    paths = ['state', 'houses', 'events', 'alarms', 'commands', f'history?zone=1&from={T}&to={T + 17000}', f'days?from={day}&to={day + 11}']

    def one(i):
        a = time.monotonic()
        rig.get(paths[i % len(paths)])
        return time.monotonic() - a
    with ThreadPoolExecutor(30) as pool:
        used = sorted(pool.map(one, range(600)))
    print(f'600 次请求，响应时间中位数 {used[300] * 1000:.0f} ms，最大值 {used[-1] * 1000:.0f} ms')
    assert used[-1] < 3


def test_robot(rig):
    """报警推送至群机器人，触发和恢复各一条；机器人地址不写入日志"""
    url = f'http://127.0.0.1:{rig.robot.port}/send?key=secret'
    assert rig.call('settings', dict(notify=dict(to='wecom', url=url)))[0] == 200
    assert rig.call('notify/test', {}) == (200, dict(ok=True, why=None)) and '测试' in rig.robot.got.pop()
    for t in range(20000, 20040):
        rig.send('state', state(t, RH=93, RHfix=93))
    until(lambda: rig.robot.got)
    assert rig.robot.got == ['【智慧大棚】1 号大棚：1 区湿度 93%，高于阈值 90% 已持续 30 分钟（1月6日 21:50）']
    for t in range(20040, 20050):
        rig.send('state', state(t))
    until(lambda: len(rig.robot.got) == 2)
    assert rig.robot.got[1] == '【智慧大棚】1 号大棚：1 区湿度已恢复正常，当前 84.9%（1月6日 22:05）'
    assert 'secret' not in rig.log() and 'secret' not in json.dumps(rig.get('commands'))


def test_firmware(rig):
    """上传固件并发起升级，控制器按指令下载的内容与上传文件一致"""
    b = bytearray(os.urandom(1_500_000))
    b[0], b[23], b[0x20:0x24], b[0x30:0x70] = 0xE9, 1, struct.pack('<I', 0xABCD5432), b'1.2.0'.ljust(32, b'\0') + b'greenhouse'.ljust(32, b'\0')
    b[-32:] = hashlib.sha256(b[:-32]).digest()
    assert rig.ask('/api/firmware', bytes(b[:-1]))[0] == 400
    code, _, text = rig.ask('/api/firmware', bytes(b))
    assert code == 200 and json.loads(text)['version'] == '1.2.0'
    got = []
    rig.c.on_message = lambda c, d, m: got.append(json.loads(m.payload))
    rig.c.subscribe('greenhouse/1/command', 1)
    time.sleep(0.3)
    n = rig.call('commands', dict(type='update'))[1]['id']
    c = until(lambda: got and got.pop())
    assert (c['id'], c['port'], c['version']) == (n, rig.http, '1.2.0')
    code, head, text = rig.ask(f"/firmware/{c['file']}", token=False)
    assert code == 200 and text == b and head['Content-Length'] == '1500000'
    rig.send('event', dict(t=T + 20050, type='reply', id=n, ok=True))
    until(lambda: rig.get('commands')[0]['ok'] is True)


def test_export(rig):
    code, head, text = rig.ask(f'/api/export?from={T + 5001}&to={T + 17000}')
    lines = text.decode('utf-8-sig').split('\r\n')
    assert code == 200 and head['Content-Type'].startswith('text/csv') and text[:3] == b'\xef\xbb\xbf'
    assert lines[0].startswith('时间,区号,区名,') and lines[1].startswith('2026-12-27 11:21,1,"1 区",16.12,84.9,83.7,')
    assert len(lines) == 1 + 12_000 * 4 + 1 and all(line.count(',') == 22 for line in lines[:-1])


def test_stop_and_backup(rig):
    """正常停止（等同于 Ctrl+C）：写入剩余数据并合并 WAL 日志后自行退出，备份文件可直接打开"""
    rig.send('state', state(20060))
    until(lambda: rig.last() == 20060)
    job = rig.jobs.pop('server')
    page = Page(rig.http, rig.token)                                     # 存在网页连接时也应能正常停止
    start = time.monotonic()
    job.send_signal(signal.CTRL_BREAK_EVENT)
    assert job.wait(15) == 0 and '已停止' in rig.log()
    print(f'停止耗时 {time.monotonic() - start:.1f} 秒')
    page.s.close()
    wal = rig.folder / 'server.db-wal'
    assert not wal.exists() or wal.stat().st_size == 0
    backup, = (rig.folder / 'backup').glob('server-*.db')
    for file in (rig.folder / 'server.db', backup):
        with sqlite3.connect(file) as db:
            assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
            assert db.execute('PRAGMA user_version').fetchone() == (1,)
        db.close()
    rig.server()
    assert rig.last() == 20060


def test_broker_password(rig):
    """MQTT 服务器启用密码认证时，凭据取自环境变量"""
    user, password, file = 'server', base64.b32encode(os.urandom(10)).decode(), rig.folder / 'users'
    subprocess.run([str(Path(SET['mosquitto']).with_name('mosquitto_passwd')), '-c', '-b', str(file), user, password], check=True, capture_output=True)
    for name in ('server', 'broker'):
        rig.kill(name)
    rig.conf.write_text(f'listener {rig.port} 127.0.0.1\nallow_anonymous false\npassword_file {file}\npersistence false\n', encoding='utf-8')
    rig.broker()
    rig.server()
    time.sleep(2)
    assert rig.get('health')['mqtt'] is False
    rig.kill('server')
    rig.server(GH_MQTT_USER=user, GH_MQTT_PASSWORD=password)
    until(lambda: rig.get('health')['mqtt'], 5)
    assert password not in rig.log()


def test_offline(lonely):
    """控制器离线满一分钟时触发离线报警"""
    a = until(lambda: lonely.get('alarms'), 70)
    assert time.monotonic() - lonely.began > 55 and [x['kind'] for x in a] == ['offline']
    assert a[0]['zone'] == 0 and a[0]['t'] == T
