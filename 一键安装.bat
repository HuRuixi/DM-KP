@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title 写作助理 - 一键安装

echo ============================================================
echo            写作助理 - 一键安装（只需运行一次）
echo ============================================================
echo.
echo  本脚本将自动完成以下步骤，全程无需手动操作：
echo    1. 检测本机 Python（没有或不能用时自动下载安装）
echo    2. 安装写作助理所需组件
echo    3. 准备配置文件
echo.
echo  安装过程中请不要关闭本窗口，并保持网络畅通。
echo ------------------------------------------------------------
echo.

REM ---------------- 第 1 步：寻找/安装 Python ----------------
set "PY="

if exist ".venv\Scripts\python.exe" (
    echo [1/4] 检测到软件文件夹里有现成的运行环境，跳过 Python 安装。
    goto :venv_ready
)

REM 逐个候选命令实测能否真正运行（版本需 3.10 以上）
REM 这样可以避开应用商店占位 python、残缺安装、版本过旧等常见坑
for %%P in ("py -3" "python" "python3") do (
    if not defined PY (
        %%~P -c "import sys,venv,ensurepip; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
        if not errorlevel 1 set "PY=%%~P"
    )
)

if defined PY goto :python_found

echo [1/4] 您的电脑没有可用的 Python，正在自动下载（约 30MB）...
set "PYVER=3.12.4"
set "PYINST=%TEMP%\python-installer.exe"
set "PYDIR=%~dp0runtime\python"

powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/%PYVER%/python-%PYVER%-amd64.exe' -OutFile '%PYINST%' -UseBasicParsing } catch { exit 1 }"
if errorlevel 1 (
    echo.
    echo [出问题] Python 下载失败，可能是网络问题。
    echo 解决办法：手动到 www.python.org 下载安装 Python 3.12，
    echo           安装时务必勾选 Add python.exe to PATH，然后重新双击本脚本。
    echo.
    pause
    exit /b 1
)

echo        下载完成，正在安装（全自动，约 1-3 分钟）...
"%PYINST%" /quiet InstallAllUsers=0 TargetDir="%PYDIR%" PrependPath=0 Include_pip=1 Include_test=0 AssociateFiles=0 Shortcuts=0
if errorlevel 1 (
    echo.
    echo [出问题] Python 自动安装失败。
    echo 解决办法：手动到 www.python.org 下载安装 Python 3.12，
    echo           安装时务必勾选 Add python.exe to PATH，然后重新双击本脚本。
    echo.
    pause
    exit /b 1
)
del "%PYINST%" >nul 2>nul

if not exist "%PYDIR%\python.exe" (
    echo.
    echo [出问题] 安装后未找到 Python，请重启电脑后再双击一次本脚本。
    echo.
    pause
    exit /b 1
)
set "PY="%PYDIR%\python.exe""
echo        Python 安装完成。
goto :venv_create

:python_found
echo [1/4] Python 已就绪。

:venv_create
echo [2/4] 正在创建独立运行环境（不影响系统其他程序）...
if exist ".venv" rmdir /s /q ".venv" >nul 2>nul
%PY% -m venv .venv
if errorlevel 1 (
    echo        第一次创建失败，清理残留后自动重试一次...
    rmdir /s /q ".venv" >nul 2>nul
    %PY% -m venv .venv
)
if errorlevel 1 (
    echo.
    echo [出问题] 运行环境创建失败，请尝试以下办法后重新双击本脚本：
    echo           1. 重启电脑；
    echo           2. 暂时关闭杀毒软件/安全管家；
    echo           3. 把本软件文件夹移到简单路径（如 D:\writing）再试。
    echo.
    pause
    exit /b 1
)

:venv_ready
set "VENVPY=.venv\Scripts\python.exe"

echo [3/4] 正在安装写作助理组件（约 1-5 分钟，取决于网速）...
"%VENVPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
"%VENVPY%" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
    echo.
    echo 普通下载源失败，正在切换国内镜像源重试...
    "%VENVPY%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --disable-pip-version-check
    if errorlevel 1 (
        echo.
        echo [出问题] 组件安装失败，请检查网络后重新双击本脚本。
        echo.
        pause
        exit /b 1
    )
)

echo [4/4] 正在准备配置文件...
if not exist ".env" (
    if exist ".env.example" copy /y ".env.example" ".env" >nul
)

echo.
echo ============================================================
echo   [OK] 安装完成！以后每次使用只需双击 启动写作助理.bat。
echo.
echo   小提示：首次使用需要 DeepSeek 的 API Key（一串 sk- 开头
echo   的密钥）。如果没有，请到 platform.deepseek.com 注册领取，
echo   然后粘贴到网页左侧的「API Key」输入框即可。
echo ============================================================
echo.
pause
