"""编译 ESP32 程序，并在乐鑫的 QEMU 里运行，不需要实物板。工具装在哪里，写在上一级目录的 local.json 里。

python firmware/esp.py build         编译
python firmware/esp.py run           运行，日志打在屏幕上，Ctrl+C 停。再运行就相当于断电重启，保存过的数据还在
python firmware/esp.py run --erase   运行之前把保存过的数据清掉
python firmware/esp.py run --id 2 --serial 5021     再开一台，管 2 号棚
python firmware/esp.py renumber 1.1.0 新程序.bin    编译好的程序另存一份，只改版本号，用来演示远程升级

ESP-IDF 的路径里不能有中文，所以先把源码复制到 local.json 的 work 目录，在那里编译。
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
    """工具目录里带着版本号，所以按样子找，装了几个版本就用最新的"""
    found = sorted(at.glob(pattern))
    if not found:
        sys.exit(f'没有找到 {at / pattern}，请看 firmware/README.md 里怎么装工具')
    return found[-1]


def env():
    path = [only('tools/cmake/*/bin'), only('tools/ninja/*'), only('tools/xtensa-esp-elf/*/xtensa-esp-elf/bin')]
    e = dict(os.environ, IDF_PATH=str(IDF), IDF_TOOLS_PATH=str(TOOLS), IDF_PYTHON_ENV_PATH=str(only('python_env/*')), PYTHONUTF8='1',
             ESP_ROM_ELF_DIR=str(only('tools/esp-rom-elfs/*')) + os.sep, PATH=os.pathsep.join([*map(str, path), os.environ['PATH']]))
    e.pop('MSYSTEM', None)                                               # ESP-IDF 不让在 Git Bash 里跑，去掉这个标记就行
    return e


def python(*args, **kw):
    subprocess.run([only('python_env/*/Scripts/python.exe'), *args], env=env(), check=True, **kw)


def build(work=WORK, hang=0):
    """在 work 里编译。hang：测试看门狗用，每隔这么多仿真分钟故意卡死一次，0 是不卡"""
    source, config = work / 'firmware', work / 'sdkconfig'
    work.mkdir(parents=True, exist_ok=True)
    new = {p.relative_to(HERE) for p in HERE.rglob('*') if p.is_file()
           and p.relative_to(HERE).parts[0] in ('main', 'components', 'CMakeLists.txt', 'sdkconfig.defaults', 'partitions.csv')}
    for p in source.rglob('*') if source.exists() else ():
        if p.is_file() and p.relative_to(source) not in new:
            p.unlink()
    for p in new:                                                        # 只复制变了的，这样第二次编译很快
        a, b = HERE / p, source / p
        if not b.exists() or a.read_bytes() != b.read_bytes():
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a, b)
    if config.exists() and config.stat().st_mtime < (source / 'sdkconfig.defaults').stat().st_mtime:
        config.unlink()                                                  # 默认配置改了，重新生成
    python(IDF / 'tools/idf.py', '-C', source, '-B', work / 'build', f'-DSDKCONFIG={config}', f'-DHANG_AT={hang}', 'build')
    print(f'编译好了：{work / "build/greenhouse.bin"}')


def renumber(b, version):
    """把编译好的程序改成另一个版本号，校验和跟着改，这样不用再编译一遍"""
    new = b[:0x30] + version.encode().ljust(32, b'\0') + b[0x50:-33]
    new += bytes([b[-33] ^ reduce(xor, b[0x30:0x50] + new[0x30:0x50])])
    return new + hashlib.sha256(new).digest()


def table():
    """分区表：{名字: (位置, 大小)}"""
    rows = [r.split(',') for r in (HERE / 'partitions.csv').read_text(encoding='utf-8').splitlines() if r and r[0] != '#']
    return {r[0].strip(): (int(r[3], 16), int(r[4], 16)) for r in rows}


def nvs(space, values, size):
    """做一块写好数据的 NVS 分区。值可以是字符串、整数或者一段字节"""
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
    """准备好一台 ESP32 的 Flash，返回文件。程序没变就原样用上次的，相当于断电再上电；程序变了，相当于用 USB 线重新烧，保存过的设定和黑匣子都还在。

    conf 是出厂时写好的配置；learned 是一开始就放进去的设定和读偏，演示时不用从头学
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
    """返回启动 QEMU 的命令。串口 0 打日志；串口 1 接到本机的一个 TCP 端口，大棚仿真连上去。
    程序用 work 里编译好的，这台 ESP32 的 Flash 放在 home 里"""
    path = flash(work / 'build', home, dict(id=id, host='10.0.2.2', port=mqtt), erase, learned)
    chip, efuse = bytearray(124), home / f'{id}.efuse'
    chip[13], chip[22] = 0x80, 0x10                                      # 芯片版本 3.0，和 ESP-IDF 自己启动 QEMU 时一样
    efuse.write_bytes(chip)
    return [str(only('tools/qemu-xtensa/*/qemu/bin/qemu-system-xtensa.exe')), '-M', 'esp32', '-m', '4M', '-nographic', '-monitor', 'none',
            '-drive', f'file={path.as_posix()},if=mtd,format=raw',
            '-drive', f'file={efuse.as_posix()},if=none,format=raw,id=efuse', '-global', 'driver=nvram.esp32.efuse,property=drive,value=efuse',
            '-nic', 'user,model=open_eth', '-serial', log, '-serial', f'tcp:127.0.0.1:{serial},server=on,wait=off']


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('what', choices=['build', 'run', 'renumber'])
    a.add_argument('rest', nargs='*', help='renumber 用：版本号，存成哪个文件')
    a.add_argument('--erase', action='store_true', help='清掉保存过的数据')
    a.add_argument('--id', default='1', help='棚号')
    a.add_argument('--serial', type=int, default=5020, help='串口接到本机的哪个 TCP 端口')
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
