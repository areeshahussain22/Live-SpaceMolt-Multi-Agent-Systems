@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python scripts\probe4.py > logs\probe\probe4_console.txt 2>&1
echo done > logs\probe\probe4.flag
