@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0demo\Demo.ps1" -Action Stop -Local
set "result=%ERRORLEVEL%"
pause
exit /b %result%
