@echo off
rem Double-click to stop the DoranDoran server. Data (DB) is kept.
cd /d "%~dp0"
docker compose -f docker-compose.team.yml down
echo.
echo Server stopped. Data is kept. (To erase all data: docker compose -f docker-compose.team.yml down -v)
pause
