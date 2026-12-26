@echo off
cd /d "%~dp0" || exit /b 1
if not exist "data\modules\cpred2049_v0.2.json" goto fail
if exist "data\modules\cpred2049_v0.1.json" del /f /q "data\modules\cpred2049_v0.1.json"
if exist "data\modules\cpred2049_v0.1.json" goto fail
echo OK - Kang Tao v0.2 installed. v0.1 absent.
pause
exit /b 0
:fail
echo Check project path and file permissions.
pause
exit /b 1
