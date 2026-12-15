@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Demo.ps1" -Action Confirm
set "result=%ERRORLEVEL%"
pause
exit /b %result%
