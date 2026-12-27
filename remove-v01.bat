@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist "data\modules\cpred2049_v0.2.json" goto fail
if exist "data\modules\cpred2049_v0.1.json" del /q "data\modules\cpred2049_v0.1.json"
if exist "data\modules\cpred2049_v0.1.json" goto fail
echo OK - V0.1 removed or already absent. V0.2 is present.
echo Remember to include this deletion in your Git commit.
popd
pause
exit /b 0
:fail
echo Check project folder and file permissions.
popd
pause
exit /b 1
