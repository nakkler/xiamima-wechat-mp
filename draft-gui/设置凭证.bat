@echo off
chcp 65001 >nul
title 设置公众号凭证
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 python，请先安装 Python 3 并加入 PATH。
    pause
    exit /b 1
)
python "设置凭证.py"
echo.
pause
