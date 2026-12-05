@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-agent.ps1"
echo.
echo Service stopped. Read the output above for details.
pause
