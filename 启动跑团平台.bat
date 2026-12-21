@echo off
cd /d "%~dp0"
title DM-KP 单人跑团平台 · 运行中（关闭本窗口即退出）
set PYTHONIOENCODING=utf-8

if not exist ".venv\Scripts\python.exe" (
    echo [错误] 未找到 .venv\Scripts\python.exe，请先创建虚拟环境并安装依赖：
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

if exist "web\dist\index.html" goto start_server

echo 未检测到前端构建产物 web\dist，正在构建前端...
pushd web
if not exist "node_modules" call npm install
call npm run build
if errorlevel 1 (
    popd
    echo [错误] 前端构建失败，请检查 Node.js 环境后重试。
    pause
    exit /b 1
)
popd

:start_server
echo ============================================================
echo   DM-KP 单人跑团平台正在启动：http://127.0.0.1:8765
echo.
echo   · 如未配置 .env，可在浏览器「设置」页临时填写 API Key，
echo     或设置环境变量 DMKP_FAKE_LLM=1 以离线模拟引擎体验。
echo   · 使用过程中【不要关闭本窗口】，关闭或按 Ctrl+C 即退出。
echo ============================================================
echo.

if not "%DMKP_NO_BROWSER%"=="1" start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765"
".venv\Scripts\python.exe" -m server

echo.
echo 跑团平台已退出。
pause
