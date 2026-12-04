@echo off
rem Double-click to start the DoranDoran server (server + DB + HTTPS tunnel).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-server.ps1"
echo.
pause
