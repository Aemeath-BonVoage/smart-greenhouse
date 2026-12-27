"""编译 ESP32 固件，并在乐鑫的 QEMU 或实物开发板上运行。工具路径由根目录的 local.json 配置。

在 QEMU 中运行，无需实物：
python firmware/esp.py build         编译固件
python firmware/esp.py run           运行固件，日志输出到终端，按 Ctrl+C 停止。再次运行等效于掉电重启，已保存的数据保留
python firmware/esp.py run --erase   清除已保存的数据后运行
python firmware/esp.py run --id 2 --serial 5021     另启动一台 ESP32，控制 2 号棚
python firmware/esp.py renumber 1.1.0 新固件.bin    将已编译的固件另存一份并修改版本号，用于演示远程升级

在实物开发板上运行，接线方法见 README.md。开发板的串口自动识别，也可用 --port COM5 指定：
python firmware/esp.py flash         编译并烧录，首次运行时输入 Wi-Fi 名称和密码；--wifi 重新输入，--erase 清除已保存的数据
python firmware/esp.py monitor       复位开发板并输出日志，按 Ctrl+C 停止
python firmware/esp.py build --board 仅编译，不烧录。renumber 同样可用 --board 选择开发板固件

ESP-IDF 不支持含中文的路径，因此先将源码复制到 local.json 中 work 指定的目录，再进行编译。
"""
import argparse
import codecs
import csv
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from functools import reduce
from getpass import getpass
from operator import xor
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent / 'local.json'
SET = json.loads(LOCAL.read_text(encoding='utf-8'))
IDF, TOOLS, WORK = (Path(SET[k]) for k in ('idf', 'idf_tools', 'work'))
BOARD = WORK.with_name(f'{WORK.name}-board')                             # 开发板固件的编译目录


def only(pattern, at=TOOLS):
    """按通配模式查找工具（目录名含版本号），存在多个版本时取最新"""
    found = sorted(at.glob(pattern))
    if not found:
        sys.exit(f'未找到 {at / pattern}，工具安装方法见 firmware/README.md')
    return found[-1]


def env():
    path = [only('tools/cmake/*/bin'), only('tools/ninja/*'), only('tools/xtensa-esp-elf/*/xtensa-esp-elf/bin')]
    e = dict(os.environ, IDF_PATH=str(IDF), IDF_TOOLS_PATH=str(TOOLS), IDF_PYTHON_ENV_PATH=str(only('python_env/*')), PYTHONUTF8='1',
             ESP_ROM_ELF_DIR=str(only('tools/esp-rom-elfs/*')) + os.sep, PATH=os.pathsep.join([*map(str, path), os.environ['PATH']]))
    e.pop('MSYSTEM', None)                                               # ESP-IDF 检测到该变量时拒绝在 Git Bash 中运行
    return e


def python(*args, check=True, **kw):
    """以 ESP-IDF 自带的 Python 环境运行"""
    return subprocess.run([only('python_env/*/Scripts/python.exe'), *args], env=env(), check=check, **kw)


def defaults(work):
    """默认配置文件。开发板在 QEMU 的配置之上叠加一份"""
    return ['sdkconfig.defaults', 'sdkconfig.board'] if work.name.endswith('-board') else ['sdkconfig.defaults']


def sources(work=WORK):
    """参与编译的源文件，相对路径"""
    return {p.relative_to(HERE) for p in HERE.rglob('*') if p.is_file()
            and p.relative_to(HERE).parts[0] in ('main', 'components', 'CMakeLists.txt', 'partitions.csv', *defaults(work))}


def current(work=WORK):
    """编译结果是否与当前源码一致"""
    out, copy = work / 'build/greenhouse.bin', work / 'firmware'
    return out.exists() and all((copy / p).exists() and (copy / p).read_bytes() == (HERE / p).read_bytes()
                                and (copy / p).stat().st_mtime <= out.stat().st_mtime for p in sources(work))


def build(work=WORK, hang=0, drop=0):
    """在 work 目录中编译，目录名以 -board 结尾时编译开发板固件。hang、drop 仅用于测试，0 表示禁用：
    控制任务每隔 hang 个仿真分钟进入一次死循环；开发板启动 drop 秒后，Wi-Fi 中断 drop 秒"""
    source, config, new = work / 'firmware', work / 'sdkconfig', sources(work)
    work.mkdir(parents=True, exist_ok=True)
    for p in source.rglob('*') if source.exists() else ():
        if p.is_file() and p.relative_to(source) not in new:
            p.unlink()
    for p in new:                                                        # 仅复制有改动的文件，以支持增量编译
        a, b = HERE / p, source / p
        if not b.exists() or a.read_bytes() != b.read_bytes():
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a, b)
    if config.exists() and config.stat().st_mtime < max((source / p).stat().st_mtime for p in defaults(work)):
        config.unlink()                                                  # 默认配置已修改，重新生成
    python(IDF / 'tools/idf.py', '-C', source, '-B', work / 'build', f'-DSDKCONFIG={config}', f'-DSDKCONFIG_DEFAULTS={";".join(defaults(work))}',
           f'-DHANG_AT={hang}', f'-DDROP_AT={drop}', 'build')
    os.utime(work / 'build/greenhouse.bin')                              # 仅修改注释时编译结果不变，更新时间戳供 current 判断
    print(f'编译完成：{work / "build/greenhouse.bin"}')


def renumber(b, version):
    """修改已编译固件的版本号并更新校验和，无需重新编译"""
    new = b[:0x30] + version.encode().ljust(32, b'\0') + b[0x50:-33]
    new += bytes([b[-33] ^ reduce(xor, b[0x30:0x50] + new[0x30:0x50])])
    return new + hashlib.sha256(new).digest()


def table():
    """返回分区表：{名称: (偏移, 大小)}"""
    rows = [r.split(',') for r in (HERE / 'partitions.csv').read_text(encoding='utf-8').splitlines() if r and r[0] != '#']
    return {r[0].strip(): (int(r[3], 16), int(r[4], 16)) for r in rows}


def nvs(space, values, size):
    """生成写入指定数据的 NVS 分区镜像。值可为字符串、整数或字节串"""
    with tempfile.TemporaryDirectory() as tmp:
        rows = [['key', 'type', 'encoding', 'value'], [space, 'namespace', '', '']]
        for k, v in values.items():
            if isinstance(v, bytes):
                (Path(tmp) / k).write_bytes(v)
                rows.append([k, 'file', 'binary', (Path(tmp) / k).as_posix()])
            else:
                rows.append([k, 'data', 'u16' if isinstance(v, int) else 'string', v])
        with open(Path(tmp) / 'in.csv', 'w', encoding='utf-8', newline='') as f:
            csv.writer(f).writerows(rows)
        python('-m', 'esp_idf_nvs_partition_gen', 'generate', 'in.csv', 'out.bin', hex(size), cwd=tmp, stdout=subprocess.DEVNULL)
        return (Path(tmp) / 'out.bin').read_bytes()


def flash(parts, home, conf, erase, learned):
    """准备一台 ESP32 的 Flash 镜像，返回文件路径。

    固件未变时沿用上次的镜像，等效于掉电重启；固件有变化时等效于经 USB 重新烧录，已保存的设定值和离线日志保留。
    conf 为出厂配置；learned 为预先写入的设定值和偏差估计，使演示无需从初始状态开始估计
    """
    at, path, note = table(), home / f'{conf["id"]}.flash', home / f'{conf["id"]}.json'
    app = hashlib.sha256((parts / 'greenhouse.bin').read_bytes()).hexdigest()
    old = json.loads(note.read_text(encoding='utf-8')) if path.exists() and note.exists() and not erase else None
    data = bytearray(path.read_bytes()) if old else bytearray(b'\xff' * (4 << 20))

    def put(where, b):
        data[where:where + len(b)] = b
    if not old or old['app'] != app:
        keep = {k: bytes(data[at[k][0]:sum(at[k])]) for k in ('nvs', 'log')}
        data[:] = b'\xff' * len(data)
        for line in (parts / 'flash_args').read_text().splitlines()[1:]:
            where, name = line.split()
            put(int(where, 16), (parts / name).read_bytes())
        for k, b in keep.items():
            put(at[k][0], b)
    if not old or old['app'] != app or old['conf'] != conf:
        put(at['config'][0], nvs('config', conf, at['config'][1]))
    if learned:
        put(at['nvs'][0], nvs('greenhouse', learned, at['nvs'][1]))
    path.write_bytes(data)
    note.write_text(json.dumps(dict(app=app, conf=conf)), encoding='utf-8')
    return path


def factory(id, host, port, **more):
    """出厂配置：棚号、服务器地址、MQTT 用户名和密码。用户名和密码取自环境变量，与后端相同"""
    return dict(id=id, host=host, port=port, **{k: os.environ[f'GH_MQTT_{k.upper()}'] for k in ('user', 'password') if os.getenv(f'GH_MQTT_{k.upper()}')}, **more)


def command(id='1', serial=5020, mqtt=1883, erase=False, learned=None, log='stdio', work=WORK, home=WORK):
    """返回启动 QEMU 的命令。串口 0 输出日志；串口 1 映射到本机的一个 TCP 端口，由大棚仿真程序连接。
    固件取自 work 目录的编译结果，Flash 镜像存放于 home 目录"""
    path = flash(work / 'build', home, factory(id, '10.0.2.2', mqtt), erase, learned)
    chip, efuse = bytearray(124), home / f'{id}.efuse'
    chip[13], chip[22] = 0x80, 0x10                                      # 芯片版本 3.0，与 ESP-IDF 启动 QEMU 时的设置一致
    efuse.write_bytes(chip)
    return [str(only('tools/qemu-xtensa/*/qemu/bin/qemu-system-xtensa.exe')), '-M', 'esp32', '-m', '4M', '-nographic', '-monitor', 'none',
            '-drive', f'file={path.as_posix()},if=mtd,format=raw',
            '-drive', f'file={efuse.as_posix()},if=none,format=raw,id=efuse', '-global', 'driver=nvram.esp32.efuse,property=drive,value=efuse',
            '-nic', 'user,model=open_eth', '-serial', log, '-serial', f'tcp:127.0.0.1:{serial},server=on,wait=off']


# ---- 实物开发板 ----
def esptool(port, *args, check=True, cwd=None):
    """对开发板执行一条 esptool 命令，返回执行结果。check 为真时，失败则输出原因并退出"""
    r = python('-m', 'esptool', '--chip', 'esp32', '--port', port, '--baud', '460800', *args, check=False, cwd=cwd,
               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', errors='replace')
    if check and r.returncode:
        sys.exit(f'{r.stdout.strip()[-1500:]}\n\n开发板 {port} 操作失败。请检查 USB 线是否支持数据传输、串口是否被其他程序占用；仍无法连接时，按住板上的 BOOT 键重试')
    return r


def ports():
    """识别已连接的 USB 串口，返回（开发板，其余串口）。开发板可响应 esptool 的握手，USB 转 TTL 模块不响应"""
    usb = python('-c', 'from serial.tools.list_ports import comports; print(*[p.device for p in comports() if p.vid])',
                 stdout=subprocess.PIPE, encoding='utf-8').stdout.split()
    why = []
    for p in usb:
        r = esptool(p, '--connect-attempts', '3', 'chip_id', check=False)
        if not r.returncode:
            return p, [x for x in usb if x != p]
        why.append(p + ('：被其他程序占用，例如正在运行的演示或串口助手' if 'port is busy' in r.stdout else
                        '：未进入下载模式，请按住开发板上的 BOOT 键重试' if 'Wrong boot mode' in r.stdout else '：无响应'))
    sys.exit('未找到 ESP32 开发板。' + ('；'.join(why) or '电脑未识别到 USB 串口，请检查 USB 线是否支持数据传输、USB 串口驱动（CP210x 或 CH340）是否已安装'))


def lan():
    """返回本机的局域网地址，可能有多个：无线网卡在前，其次按跃点数排序。代理软件和虚拟机的网卡仅在没有实体网卡时采用"""
    script = """Get-NetRoute -AddressFamily IPv4 -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | ForEach-Object {
        $r = $_; $a = Get-NetAdapter -InterfaceIndex $r.ifIndex -ErrorAction SilentlyContinue
        $m = $r.RouteMetric + (Get-NetIPInterface -InterfaceIndex $r.ifIndex -AddressFamily IPv4).InterfaceMetric
        Get-NetIPAddress -InterfaceIndex $r.ifIndex -AddressFamily IPv4 | ForEach-Object {
            "$([int](-not $a -or $a.Virtual)) $([int]($a.NdisPhysicalMedium -ne 9)) $m $($_.IPAddress)" } }"""
    out = subprocess.run(['powershell', '-NoProfile', '-Command', script], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    rows = sorted((*map(int, r[:3]), r[3]) for r in map(str.split, out.splitlines()) if len(r) == 4)
    return list(dict.fromkeys(r[3] for r in rows if r[0] == rows[0][0]))


def wifi(ask=False):
    """返回 Wi-Fi 名称和密码。首次使用时由用户输入，保存于 local.json，该文件不纳入版本控制；ask 表示重新输入"""
    while ask or 'wifi' not in SET:
        print('ESP32 仅支持 2.4 GHz 频段的 Wi-Fi，电脑须接入同一网络')
        ssid, key = input('Wi-Fi 名称：'), getpass('Wi-Fi 密码（输入时不显示，无密码时直接按回车）：')
        if not 1 <= len(ssid.encode()) <= 32 or key and not 8 <= len(key.encode()) <= 64:
            print('名称须为 1～32 字节，密码须为 8～64 位，请重新输入')
            continue
        SET['wifi'], ask = dict(ssid=ssid, key=key), False
        LOCAL.write_text(json.dumps(SET, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return SET['wifi']


def burn(port, conf, learned=None, erase=False, parts=BOARD / 'build'):
    """烧录开发板。板上固件与编译结果相同时跳过固件部分；出厂配置每次写入。

    已保存的设定值、偏差估计和离线日志默认保留，erase 表示清除；conf、learned 的含义与 flash 相同
    """
    at, app = table(), (parts / 'flash_args').read_text().split()
    k = app.index('ota_data_initial.bin') - 1                            # 启动分区的记录，首次启动时由引导程序改写，因此不参与比较，每次写回初始内容
    app, slot = app[:k] + app[k + 2:], app[k:k + 2]
    same = not esptool(port, 'verify_flash', *app, check=False, cwd=parts).returncode
    for k in ('nvs', 'log') if erase else ():
        esptool(port, 'erase_region', *map(hex, at[k]))
    with tempfile.TemporaryDirectory() as tmp:
        data = slot if same else [*app, *slot]
        new = {'config': nvs('config', conf, at['config'][1])} | ({'nvs': nvs('greenhouse', learned, at['nvs'][1])} if learned else {})
        for k, b in new.items():
            (Path(tmp) / k).write_bytes(b)
            data = [*data, hex(at[k][0]), str(Path(tmp) / k)]
        esptool(port, 'write_flash', *data, cwd=parts)
    return not same


def monitor(port):
    """复位开发板并持续输出日志，拔插 USB 线后自动恢复"""
    import serial                                                        # ESP-IDF 的 Python 环境和 .venv 均已安装
    s, reset, lost = serial.serial_for_url(port, do_not_open=True, baudrate=115200, timeout=0.2), True, False
    text = codecs.getincrementaldecoder('utf-8')('replace')              # 一个汉字的字节可能分两次到达
    sys.stdout.reconfigure(errors='replace', newline='')                 # 日志的换行符已是 \r\n，不再转换
    while True:
        try:
            s.dtr, s.rts = False, reset                                  # RTS 有效时 EN 引脚为低电平，芯片复位；DTR 无效时从 Flash 启动
            with s:
                time.sleep(0.1)
                s.rts, reset = False, False
                if lost:
                    print(f'{port} 已恢复连接', flush=True)
                lost = False
                while True:
                    print(text.decode(s.read(s.in_waiting or 1)), end='', flush=True)
        except serial.SerialException as e:
            if not lost:
                print(f'{port} 无法打开或已断开，每秒重试一次：{e}', flush=True)
            lost = True
            time.sleep(1)


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('what', choices=['build', 'run', 'renumber', 'flash', 'monitor'])
    a.add_argument('rest', nargs='*', help='renumber 的参数：版本号、输出文件')
    a.add_argument('--erase', action='store_true', help='清除已保存的数据')
    a.add_argument('--id', default='1', help='棚号')
    a.add_argument('--serial', type=int, default=5020, help='QEMU 的串口 1 映射到的本机 TCP 端口')
    a.add_argument('--board', action='store_true', help='build、renumber 使用开发板固件')
    a.add_argument('--port', help='开发板的串口，默认自动识别')
    a.add_argument('--host', help='写入开发板的服务器地址，默认为本机的局域网地址')
    a.add_argument('--wifi', action='store_true', help='重新输入 Wi-Fi 名称和密码')
    a = a.parse_args()
    if a.what == 'build':
        build(BOARD if a.board else WORK)
    elif a.what == 'flash':
        host = a.host or next(iter(lan()), None) or sys.exit('未检测到局域网连接，请连接网络，或用 --host 指定服务器地址')
        conf = factory(a.id, host, 1883, **wifi(a.wifi))
        build(BOARD)
        port = a.port or ports()[0]
        print(f'正在烧录 {port}，约需 20 s')
        burn(port, conf, erase=a.erase)
        print(f'烧录完成。{a.id} 号棚，服务器 {host}，Wi-Fi {conf["ssid"]}')
    elif a.what == 'monitor':
        port = a.port or ports()[0]
        try:
            if importlib.util.find_spec('serial'):
                monitor(port)
            else:                                                        # 当前 Python 未安装 pyserial，改用 ESP-IDF 的环境运行
                python(HERE / 'esp.py', 'monitor', '--port', port, check=False)
        except KeyboardInterrupt:
            pass
    elif a.what == 'renumber':
        version, to = a.rest
        Path(to).write_bytes(renumber(((BOARD if a.board else WORK) / 'build/greenhouse.bin').read_bytes(), version))
    else:
        try:
            subprocess.run(command(a.id, a.serial, erase=a.erase))
        except KeyboardInterrupt:
            pass
