"""实物开发板相关程序的测试，无需实物：以 QEMU 的下载模式代替开发板，检查烧录；以 TCP 串口代替 USB 转 TTL 模块，检查总线通信。

先编译固件（python firmware/esp.py build），再运行：python -m pytest tests/test_board.py -q
"""
import hashlib
import json
import os
import select
import socket
import subprocess
import sys
from types import SimpleNamespace
import numpy as np
import pytest
import serial.urlhandler.protocol_socket
import esp
from pc import history
from plant import Line, Plant, Slaves, crc16
from test_esp32 import DATE, Bench, bench, bias, free                    # noqa: F401  bench 为测试夹具
from test_server import refused, until

PARTS = esp.WORK / 'build'


@pytest.fixture
def chip(tmp_path):
    """一台处于下载模式的 ESP32，Flash 为空，返回其串口。与实物按住 BOOT 键上电后的状态相同"""
    port = free()
    command = esp.command(serial=free(), log=f'tcp:127.0.0.1:{port},server=on,wait=off', home=tmp_path)
    (tmp_path / '1.flash').write_bytes(b'\xff' * (4 << 20))
    (tmp_path / '1.json').unlink()
    job = subprocess.Popen([*command, '-global', 'driver=esp32.gpio,property=strap_mode,value=0x0f'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until(lambda: not refused(port))
    yield f'socket://127.0.0.1:{port}'
    job.kill()
    job.wait()


def test_burn(chip, tmp_path):
    """首次烧录写入全部内容；固件相同时再次烧录仅更新出厂配置和启动分区的记录，已保存的数据保留；清除后设定值和离线日志为空"""
    at, conf = esp.table(), dict(id='1', host='192.168.1.10', port=1883, ssid='实验室,"2.4G"', key='a,b "c" 12')

    def read(k):
        return (tmp_path / '1.flash').read_bytes()[at[k][0]:sum(at[k])]
    app = (PARTS / 'greenhouse.bin').read_bytes()
    assert esp.burn(chip, conf, learned=dict(check=b'x' * 100), parts=PARTS)
    assert read('ota_0')[:len(app)] == app and read('otadata') == (PARTS / 'ota_data_initial.bin').read_bytes()
    assert b'x' * 100 in read('nvs')
    for k in ('host', 'ssid', 'key'):
        assert conf[k].encode() + b'\0' in read('config')

    (tmp_path / 'slot').write_bytes(b'\1' + bytes(31))                   # 首次启动时，引导程序改写启动分区的记录
    esp.esptool(chip, 'write_flash', hex(at['otadata'][0]), str(tmp_path / 'slot'))
    assert not esp.burn(chip, conf | dict(host='192.168.1.20'), parts=PARTS)
    assert read('otadata') == (PARTS / 'ota_data_initial.bin').read_bytes()
    assert b'192.168.1.20\0' in read('config') and b'192.168.1.10\0' not in read('config') and b'x' * 100 in read('nvs')
    assert not esp.burn(chip, conf, erase=True, parts=PARTS)
    assert set(read('nvs')) == set(read('log')) == {0xFF} and read('ota_0')[:len(app)] == app


def test_run_after_burn(chip, bench, tmp_path, monkeypatch):             # noqa: F811
    """烧录后开机：控制器采用写入的设定值和偏差估计，经串口控制大棚"""
    monkeypatch.setattr(serial.urlhandler.protocol_socket.Serial, 'in_waiting', property(      # 与 COM 口一致，返回全部待读取的字节数，原实现最多返回 1
        lambda s: len(s._socket.recv(4096, socket.MSG_PEEK)) if select.select([s._socket], [], [], 0)[0] else 0))
    old = history(5, days=1)
    b = bench(old['plant'])
    conf = esp.factory('1', '10.0.2.2', b.rig.port)
    esp.burn(chip, conf, old['learned'], erase=True, parts=PARTS)
    (tmp_path / '1.json').write_text(json.dumps(dict(app=hashlib.sha256((PARTS / 'greenhouse.bin').read_bytes()).hexdigest(), conf=conf)), encoding='utf-8')
    b.world.line = Line(f'socket://127.0.0.1:{b.serial}')                # 与 COM 口使用同一段代码
    b.world.slaves.u[:] = old['u']
    b.on()
    rh = b.run(60)
    assert b.late == [] and np.abs(rh - 84).max() < 3
    assert '恢复偏差估计' in b.log() and '恢复设定值' in b.log()
    assert np.abs(bias(b.of('state')[-1])).max() < 8


def test_stale_requests_are_dropped(monkeypatch):
    """打开串口前积压的请求全部丢弃，此后的请求正常响应"""
    ask = bytes([1, 4, 0, 0, 0, 4])
    ask += crc16(ask)
    sent, came = [], [ask * 512, ask * 3 + ask[:2], b'', ask[:1], ask[1:]]
    monkeypatch.setattr(serial, 'serial_for_url', lambda *a, **kw: SimpleNamespace(read=lambda n: came.pop(0) if came else b'', write=sent.append, close=None, in_waiting=7))
    slaves = Slaves(Plant(1, days=3))
    Line('COM1').swap(slaves, 0.01)
    assert sent == [slaves.feed(ask)] and not came


def test_unplugged(capsys):
    """串口不存在时每秒重试，仅提示一次，仿真不退出"""
    line = Line('COM250')
    for _ in range(3):
        line.next = min(line.next, 1e-9) if line.next else 0.0
        line.swap(None, 0.01)
    assert line.s is None and capsys.readouterr().out.count('暂时无法连接') == 1


def test_find_ports(monkeypatch):
    """返回开发板和其余串口；未找到开发板时，逐个说明原因"""
    said = {'COM3': "Could not open COM3, the port is busy or doesn't exist.", 'COM5': 'Wrong boot mode detected (0x13)!', 'COM7': 'No serial data received.'}
    monkeypatch.setattr(esp, 'python', lambda *a, **kw: SimpleNamespace(stdout='COM3 COM5 COM7'))
    monkeypatch.setattr(esp, 'esptool', lambda port, *a, **kw: SimpleNamespace(returncode=int(port in said), stdout=said.get(port)))
    with pytest.raises(SystemExit, match='COM3：被其他程序占用.*COM5：未进入下载模式.*COM7：无响应'):
        esp.ports()
    del said['COM5']
    assert esp.ports() == ('COM5', ['COM3', 'COM7'])


def test_monitor():
    """日志原样输出，汉字的字节分开到达时不出现乱码；串口断开时提示一次"""
    log = '已连接 实验室，信号强度 -47 dBm\n'
    with socket.create_server(('127.0.0.1', 0)) as server:
        job = subprocess.Popen([sys.executable, '-u', esp.HERE / 'esp.py', 'monitor', '--port', f'socket://127.0.0.1:{server.getsockname()[1]}'],
                               stdout=subprocess.PIPE, env=os.environ | dict(PYTHONUTF8='1'), encoding='utf-8')
        s, _ = server.accept()
        with s:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for b in log.encode():
                s.sendall(bytes([b]))
            assert job.stdout.readline() == log
    try:
        assert '无法打开或已断开' in job.stdout.readline()
        with pytest.raises(subprocess.TimeoutExpired):
            job.wait(3)
    finally:
        job.kill()
    assert job.stdout.read() == ''


def test_lan_address():
    """返回本机的地址，不重复"""
    here = esp.lan()
    assert len(set(here)) == len(here) and set(here) <= set(socket.gethostbyname_ex(socket.gethostname())[2])
