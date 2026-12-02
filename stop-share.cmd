@echo off
cd /d "%~dp0"
.\.venv\Scripts\python.exe scripts\share_geo.py stop
pause
