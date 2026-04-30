@echo off
set PYTHONDONTWRITEBYTECODE=1
cd /d "%~dp0"
python -B outlook_connector.py sync
