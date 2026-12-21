@echo off
cd /d "%~dp0"
title 写作助理 · 运行中（关闭本窗口即退出）
set PYTHONIOENCODING=utf-8

REM 没安装就先自动安装
if not exist ".venv\Scripts\python.exe" (
    echo 检测到还没有安装，正在为你运行一键安装...
    echo.
    call "%~dp0一键安装.bat"
    if not exist ".venv\Scripts\python.exe" exit /b 1
)

echo ============================================================
echo   写作助理正在启动，稍后会自动打开浏览器页面。
echo.
echo   · 如果没有自动打开，请手动在浏览器输入：http://localhost:8501
echo   · 使用过程中【不要关闭本黑色窗口】，关闭即退出程序
echo   · 想退出：直接关闭本窗口，或按 Ctrl+C
echo ============================================================
echo.

".venv\Scripts\python.exe" -m streamlit run app.py --server.headless=false --browser.gatherUsageStats=false

echo.
echo 写作助理已退出。
pause
