@echo off
rem Start Nida on this PC and open it in the browser. Double-click this file.
rem   start-nida.cmd -AutoStart        also start Nida by itself when you sign in to Windows
rem   start-nida.cmd -RemoveAutoStart  stop starting by itself
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-nida.ps1" %*
if errorlevel 1 pause
