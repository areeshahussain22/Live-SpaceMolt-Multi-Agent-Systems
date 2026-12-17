@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python scripts\stats.py > logs\stats_console.txt 2>&1
echo done > logs\stats.flag
