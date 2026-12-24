"""构建 Android 安装包：python web/apk.py，输出为根目录下的 智慧大棚.apk，可直接在手机上安装。

工具路径由根目录的 local.json 配置：java 为 JDK 21，android 为 Android SDK，gradle 为构建依赖的缓存目录。
首次构建需联网下载数百 MB 的依赖。
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
APK = HERE.parent / '智慧大棚.apk'


def run(*args, at=HERE, **more):
    subprocess.run([shutil.which(str(args[0])) or str(args[0]), *map(str, args[1:])], cwd=at, env={**os.environ, **more}, check=True)


def main():
    have = json.loads((HERE.parent / 'local.json').read_text(encoding='utf-8'))
    run('pnpm', 'run', 'build')
    run('pnpm', 'exec', 'cap', 'sync', 'android')
    run(HERE / 'android/gradlew.bat', '--no-daemon', '--console=plain', '--max-workers=4', 'assembleRelease', at=HERE / 'android',
        JAVA_HOME=have['java'], ANDROID_HOME=have['android'], GRADLE_USER_HOME=have['gradle'])
    shutil.copyfile(HERE / 'android/app/build/outputs/apk/release/app-release.apk', APK)
    print(f'构建完成：{APK}，{APK.stat().st_size / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
