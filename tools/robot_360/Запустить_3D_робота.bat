@echo off
cd /d "%~dp0"
start "" http://localhost:8765/robot_360_viewer.html
py -m http.server 8765
pause
