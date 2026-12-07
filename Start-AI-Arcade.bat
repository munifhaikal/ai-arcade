@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -OpenBrowser %*
set "arcade_exit=%ERRORLEVEL%"
if not "%arcade_exit%"=="0" pause
exit /b %arcade_exit%
