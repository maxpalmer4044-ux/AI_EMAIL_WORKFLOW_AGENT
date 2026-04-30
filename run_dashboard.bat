@echo off
set PYTHONDONTWRITEBYTECODE=1
cd /d "%~dp0"
python -B dashboard_server.py --host 127.0.0.1 --port 8765
