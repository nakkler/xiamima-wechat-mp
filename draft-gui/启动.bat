@echo off
chcp 65001 >nul
title 虾米码草稿助手
cd /d "%~dp0"

echo 正在启动虾米码草稿助手...
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 python，请先安装 Python 3 并加入 PATH。
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

python app.py

echo.
echo 服务已停止。
pause
