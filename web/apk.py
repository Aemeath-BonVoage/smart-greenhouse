"""构建 Android 安装包和在线更新文件：python web/apk.py

输出：
    智慧大棚.apk                    安装包，位于根目录，可直接在手机上安装
    web/dist/update.json            版本信息与签名
    web/dist/update.gz              全部网页文件，供已安装的 APP 在线更新
    web/dist/smart-greenhouse.apk   安装包，供原生部分有变化时更新

后端随网页一同提供 web/dist 中的更新文件，APP 连接服务器后自动检查。在 GitHub 发布新版本时，应同时上传后三个文件。
版本号在 package.json 中定义：version 每次发布时递增；shell 仅在 android 目录或原生插件有变化时递增。更新内容取自 CHANGELOG.md。

工具路径由根目录的 local.json 配置：java 为 JDK 21，android 为 Android SDK，gradle 为构建依赖的缓存目录。
首次构建需联网下载数百 MB 的依赖。
"""
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
APK, DIST = HERE.parent / '智慧大棚.apk', HERE / 'dist'
KEYS = Path.home() / '.android/debug.keystore'                           # Android 调试密钥。密钥改变后，已安装的 APP 无法再更新


def run(*args, at=HERE, **more):
    subprocess.run([shutil.which(str(args[0])) or str(args[0]), *map(str, args[1:])], cwd=at, env={**os.environ, **more}, check=True)


def keys(java):
    """调试密钥不存在时生成，名称、密码和有效期与 Android 构建工具生成的相同"""
    KEYS.parent.mkdir(exist_ok=True)
    run(Path(java) / 'bin/keytool', '-genkeypair', '-keystore', KEYS, '-alias', 'androiddebugkey', '-storepass', 'android', '-keypass', 'android',
        '-keyalg', 'RSA', '-keysize', 2048, '-validity', 10950, '-dname', 'C=US, O=Android, CN=Android Debug')


def sign(java, do, data=b''):
    """do 为 key 时返回公钥，为 sign 时返回 data 的签名"""
    return subprocess.run([Path(java) / 'bin/java', HERE / 'Sign.java', KEYS, do], input=data, capture_output=True, check=True).stdout.decode()


def notes(version):
    """返回 CHANGELOG.md 中该版本的更新内容"""
    part = re.search(rf'^## {re.escape(version)}$(.*?)(?=^## |\Z)', (HERE.parent / 'CHANGELOG.md').read_text(encoding='utf-8'), re.M | re.S)
    return re.findall(r'^- (.+)$', part[1], re.M) if part else sys.exit(f'CHANGELOG.md 中没有 {version} 版的更新内容')


def pack(folder):
    """将网页文件打包为 gzip 压缩的 JSON：{相对路径: 内容}。网页文件均为文本"""
    files = {p.relative_to(folder).as_posix(): p.read_bytes().decode('utf-8') for p in sorted(folder.rglob('*')) if p.is_file()}
    return gzip.compress(json.dumps(files, ensure_ascii=False).encode('utf-8'), 9, mtime=0)


def release(have, web, apk, out):
    """在 out 目录中生成更新文件。update.json 最后写入，避免 APP 在此期间读取到不完整的更新"""
    info = json.loads((HERE / 'package.json').read_text(encoding='utf-8'))
    shutil.copyfile(apk, out / 'smart-greenhouse.apk')
    (out / 'update.gz').write_bytes(web)
    data = json.dumps(dict(version=info['version'], shell=info['shell'], notes=notes(info['version']), size=len(web),
                           sha256=hashlib.sha256(web).hexdigest(), apk=apk.stat().st_size, apkSha256=hashlib.sha256(apk.read_bytes()).hexdigest()),
                      ensure_ascii=False)
    (out / 'update.json').write_text(json.dumps(dict(data=data, sign=sign(have['java'], 'sign', data.encode('utf-8')))), encoding='utf-8')


def main():
    have = json.loads((HERE.parent / 'local.json').read_text(encoding='utf-8'))
    notes(json.loads((HERE / 'package.json').read_text(encoding='utf-8'))['version'])                      # 先检查更新日志，再开始构建
    tools = dict(JAVA_HOME=have['java'], ANDROID_HOME=have['android'], GRADLE_USER_HOME=have['gradle'])
    if not KEYS.exists():
        keys(have['java'])
    run('pnpm', 'run', 'build', VITE_UPDATE_KEY=sign(have['java'], 'key'))
    web = pack(DIST)
    run('pnpm', 'exec', 'cap', 'sync', 'android')
    run(HERE / 'android/gradlew.bat', '--no-daemon', '--console=plain', '--max-workers=4', 'assembleRelease', at=HERE / 'android', **tools)
    shutil.copyfile(HERE / 'android/app/build/outputs/apk/release/app-release.apk', APK)
    release(have, web, APK, DIST)
    print(f'构建完成：{APK}，{APK.stat().st_size / 1e6:.1f} MB；更新包 {len(web) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
