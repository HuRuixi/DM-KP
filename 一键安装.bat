@echo off
setlocal
cd /d "%~dp0"
title DM-KP 单人跑团平台 - 一键安装
set PYTHONIOENCODING=utf-8

echo ============================================================
echo        DM-KP 单人跑团平台 ^& 写作助理 - 一键安装
echo ============================================================
echo.
echo  本脚本将自动完成以下步骤（只需首次运行）：
echo    1. 检测本机 Python 3.10+（未安装时自动下载）
echo    2. 创建独立虚拟环境 .venv
echo    3. 安装 Python 后端与跑团引擎依赖
echo    4. 安装并构建前端 Web 界面（web\dist）
echo    5. 准备默认配置文件 .env
echo.
echo  安装过程中请不要关闭本窗口，并保持网络畅通。
echo ------------------------------------------------------------
echo.

REM ---------------- 第 1 步：检测/安装 Python ----------------
set "PY_CMD="
set "PY_EXE="

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
    if not errorlevel 1 (
        echo [1/5] 检测到现成的虚拟环境 .venv，跳过 Python 安装与环境创建。
        goto :venv_ready
    )
    echo [1/5] 检测到已有 .venv 但无法正常运行，将重新创建...
)

REM 逐个候选命令实测能否真正运行（版本需 3.10 以上，且具备 venv/ensurepip）
for %%P in ("py -3" "python" "python3") do (
    if not defined PY_CMD (
        %%~P -c "import sys,venv,ensurepip; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
        if not errorlevel 1 set "PY_CMD=%%~P"
    )
)

if defined PY_CMD goto :python_found

echo [1/5] 未检测到可用的 Python 3.10+，正在自动下载 Python 3.12（约 30MB）...
set "PYVER=3.12.4"
set "PYINST=%TEMP%\python-installer.exe"
set "PYDIR=%~dp0runtime\python"

powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/%PYVER%/python-%PYVER%-amd64.exe' -OutFile '%PYINST%' -UseBasicParsing } catch { exit 1 }"
if errorlevel 1 (
    echo.
    echo [出问题] Python 下载失败，可能是网络问题。
    echo 解决办法：手动到 https://www.python.org 下载安装 Python 3.12，
    echo           安装时务必勾选 Add python.exe to PATH，然后重新双击本脚本。
    echo.
    goto :fail
)

echo        下载完成，正在静默安装（约 1-3 分钟）...
"%PYINST%" /quiet InstallAllUsers=0 TargetDir="%PYDIR%" PrependPath=0 Include_pip=1 Include_test=0 AssociateFiles=0 Shortcuts=0
if errorlevel 1 (
    echo.
    echo [出问题] Python 自动安装失败。
    echo 解决办法：手动到 https://www.python.org 下载安装 Python 3.12，
    echo           安装时务必勾选 Add python.exe to PATH，然后重新双击本脚本。
    echo.
    goto :fail
)
del "%PYINST%" >nul 2>nul

if not exist "%PYDIR%\python.exe" (
    echo.
    echo [出问题] 安装后未找到 Python，请重启电脑后再双击一次本脚本。
    echo.
    goto :fail
)
set "PY_EXE=%PYDIR%\python.exe"
echo        Python 安装完成。
goto :venv_create

:python_found
echo [1/5] Python 已就绪（%PY_CMD%）。

REM ---------------- 第 2 步：创建虚拟环境 ----------------
:venv_create
echo [2/5] 正在创建独立运行环境 .venv...
if exist ".venv" rmdir /s /q ".venv" >nul 2>nul
if defined PY_EXE (
    "%PY_EXE%" -m venv .venv
) else (
    %PY_CMD% -m venv .venv
)
if errorlevel 1 (
    echo        第一次创建失败，清理残留后自动重试一次...
    rmdir /s /q ".venv" >nul 2>nul
    if defined PY_EXE (
        "%PY_EXE%" -m venv .venv
    ) else (
        %PY_CMD% -m venv .venv
    )
)
if errorlevel 1 (
    echo.
    echo [出问题] 运行环境创建失败，请尝试以下办法后重新双击本脚本：
    echo           1. 重启电脑；
    echo           2. 暂时关闭杀毒软件/安全管家；
    echo           3. 把本软件文件夹移到无中文/无空格的简单路径（如 D:\DM-KP）再试。
    echo.
    goto :fail
)

REM ---------------- 第 3 步：安装 Python 依赖 ----------------
:venv_ready
set "VENVPY=.venv\Scripts\python.exe"

echo [3/5] 正在安装 Python 后端与引擎依赖（约 1-5 分钟，取决于网速）...
"%VENVPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
"%VENVPY%" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
    echo.
    echo        默认源安装失败，正在切换清华镜像源重试...
    "%VENVPY%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --disable-pip-version-check
    if errorlevel 1 (
        echo.
        echo [出问题] Python 组件安装失败，请检查网络后重新双击本脚本。
        echo.
        goto :fail
    )
)

REM ---------------- 第 4 步：安装并构建前端 SPA ----------------
echo [4/5] 正在检查 Node.js 并构建前端 Web 界面...
where npm >nul 2>nul
if errorlevel 1 (
    if exist "web\dist\index.html" (
        echo        [提示] 未检测到 Node.js/npm，但已存在现成的前端产物 web\dist，跳过构建。
        goto :prepare_env
    )
    echo.
    echo [出问题] 未检测到 Node.js / npm，无法构建前端界面。
    echo 解决办法：请到 https://nodejs.org 下载安装 Node.js 18+（LTS 版本），
    echo           安装完成后重新打开窗口并双击本脚本。
    echo.
    goto :fail
)

pushd web
if not exist "node_modules" (
    echo        正在安装前端依赖（npm install）...
    call npm install
    if errorlevel 1 (
        echo        默认 npm 源失败，正在切换国内镜像源重试...
        call npm install --registry=https://registry.npmmirror.com
        if errorlevel 1 (
            popd
            echo.
            echo [出问题] 前端依赖安装失败，请检查网络后重试。
            echo.
            goto :fail
        )
    )
)
echo        正在构建前端生产包（npm run build）...
call npm run build
if errorlevel 1 (
    popd
    echo.
    echo [出问题] 前端构建失败，请检查上方报错信息。
    echo.
    goto :fail
)
popd

REM ---------------- 第 5 步：准备配置文件 ----------------
:prepare_env
echo [5/5] 正在准备配置文件...
if not exist ".env" (
    if exist ".env.example" copy /y ".env.example" ".env" >nul
)

echo.
echo ============================================================
echo   [OK] 安装完成！
echo.
echo   · 启动 Web 单人跑团平台（含写作工坊）：双击 启动跑团平台.bat
echo   · 启动原版 Streamlit 写作助理：双击 启动写作助理.bat
echo.
echo   小提示：首次使用需在 .env 或浏览器「设置」页填写 API Key；
echo   若想无密钥离线体验，可设置环境变量 DMKP_FAKE_LLM=1 后启动。
echo ============================================================
echo.
if not "%DMKP_NO_PAUSE%"=="1" pause
exit /b 0

:fail
if not "%DMKP_NO_PAUSE%"=="1" pause
exit /b 1
