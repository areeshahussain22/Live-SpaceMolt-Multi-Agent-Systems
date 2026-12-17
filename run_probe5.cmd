@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python scripts\probe5.py > logs\probe\probe5_console.txt 2>&1
echo done > logs\probe\probe5.flag
