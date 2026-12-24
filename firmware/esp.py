"""编译 ESP32 固件，并在乐鑫的 QEMU 中运行，无需实物开发板。工具路径由根目录的 local.json 配置。

python firmware/esp.py build         编译固件
python firmware/esp.py run           运行固件，日志输出到终端，按 Ctrl+C 停止。再次运行等效于掉电重启，已保存的数据保留
python firmware/esp.py run --erase   清除已保存的数据后运行
python firmware/esp.py run --id 2 --serial 5021     另启动一台 ESP32，控制 2 号棚
python firmware/esp.py renumber 1.1.0 新固件.bin    将已编译的固件另存一份并修改版本号，用于演示远程升级

ESP-IDF 不支持含中文的路径，因此先将源码复制到 local.json 中 work 指定的目录，再进行编译。
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import reduce
from operator import xor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SET = json.loads((HERE.parent / 'local.json').read_text(encoding='utf-8'))
IDF, TOOLS, WORK = (Path(SET[k]) for k in ('idf', 'idf_tools', 'work'))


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


def python(*args, **kw):
    subprocess.run([only('python_env/*/Scripts/python.exe'), *args], env=env(), check=True, **kw)


def build(work=WORK, hang=0):
    """在 work 目录中编译。hang：仅用于看门狗测试，控制任务每隔 hang 个仿真分钟进入一次死循环，0 表示禁用"""
    source, config = work / 'firmware', work / 'sdkconfig'
    work.mkdir(parents=True, exist_ok=True)
    new = {p.relative_to(HERE) for p in HERE.rglob('*') if p.is_file()
           and p.relative_to(HERE).parts[0] in ('main', 'components', 'CMakeLists.txt', 'sdkconfig.defaults', 'partitions.csv')}
    for p in source.rglob('*') if source.exists() else ():
        if p.is_file() and p.relative_to(source) not in new:
            p.unlink()
    for p in new:                                                        # 仅复制有改动的文件，以支持增量编译
        a, b = HERE / p, source / p
        if not b.exists() or a.read_bytes() != b.read_bytes():
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a, b)
    if config.exists() and config.stat().st_mtime < (source / 'sdkconfig.defaults').stat().st_mtime:
        config.unlink()                                                  # 默认配置已修改，重新生成
    python(IDF / 'tools/idf.py', '-C', source, '-B', work / 'build', f'-DSDKCONFIG={config}', f'-DHANG_AT={hang}', 'build')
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
        rows = ['key,type,encoding,value', f'{space},namespace,,']
        for k, v in values.items():
            if isinstance(v, bytes):
                (Path(tmp) / k).write_bytes(v)
                rows.append(f'{k},file,binary,{(Path(tmp) / k).as_posix()}')
            else:
                rows.append(f'{k},data,{"u16" if isinstance(v, int) else "string"},{v}')
        (Path(tmp) / 'in.csv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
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


def command(id='1', serial=5020, mqtt=1883, erase=False, learned=None, log='stdio', work=WORK, home=WORK):
    """返回启动 QEMU 的命令。串口 0 输出日志；串口 1 映射到本机的一个 TCP 端口，由大棚仿真程序连接。
    固件取自 work 目录的编译结果，Flash 镜像存放于 home 目录。MQTT 的用户名和密码取自环境变量，与后端相同"""
    login = {k: os.environ[f'GH_MQTT_{k.upper()}'] for k in ('user', 'password') if os.getenv(f'GH_MQTT_{k.upper()}')}
    path = flash(work / 'build', home, dict(id=id, host='10.0.2.2', port=mqtt) | login, erase, learned)
    chip, efuse = bytearray(124), home / f'{id}.efuse'
    chip[13], chip[22] = 0x80, 0x10                                      # 芯片版本 3.0，与 ESP-IDF 启动 QEMU 时的设置一致
    efuse.write_bytes(chip)
    return [str(only('tools/qemu-xtensa/*/qemu/bin/qemu-system-xtensa.exe')), '-M', 'esp32', '-m', '4M', '-nographic', '-monitor', 'none',
            '-drive', f'file={path.as_posix()},if=mtd,format=raw',
            '-drive', f'file={efuse.as_posix()},if=none,format=raw,id=efuse', '-global', 'driver=nvram.esp32.efuse,property=drive,value=efuse',
            '-nic', 'user,model=open_eth', '-serial', log, '-serial', f'tcp:127.0.0.1:{serial},server=on,wait=off']


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('what', choices=['build', 'run', 'renumber'])
    a.add_argument('rest', nargs='*', help='renumber 的参数：版本号、输出文件')
    a.add_argument('--erase', action='store_true', help='清除已保存的数据')
    a.add_argument('--id', default='1', help='棚号')
    a.add_argument('--serial', type=int, default=5020, help='串口 1 映射到的本机 TCP 端口')
    a = a.parse_args()
    if a.what == 'build':
        build()
    elif a.what == 'renumber':
        version, to = a.rest
        Path(to).write_bytes(renumber((WORK / 'build/greenhouse.bin').read_bytes(), version))
    else:
        try:
            subprocess.run(command(a.id, a.serial, erase=a.erase))
        except KeyboardInterrupt:
            pass
