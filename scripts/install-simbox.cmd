@echo off
rem Nida SIM Box installer for Windows: double-click, or run  scripts\install-simbox.cmd ABCD-2345 [Nida API URL]
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-simbox.ps1" %*
echo.
pause
