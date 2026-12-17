@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python scripts\probe3.py > logs\probe\probe3_console.txt 2>&1
echo done > logs\probe\probe3.flag
