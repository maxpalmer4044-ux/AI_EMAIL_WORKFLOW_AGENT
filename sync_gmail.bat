@echo off
set PYTHONDONTWRITEBYTECODE=1
cd /d "%~dp0"
python -B gmail_connector.py sync
