@echo off
rem 双击启动演示，等同于 python demo.py；支持相同的命令行参数，例如 demo --speed 3
chcp 65001 >nul
cd /d "%~dp0"
.venv\Scripts\python.exe -X utf8 demo.py %*
pause
