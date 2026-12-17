@echo off
cd /d "%~dp0"
if exist logs\probe\done.flag del logs\probe\done.flag
call .venv\Scripts\activate.bat
python -m scripts.probe > logs\probe\console.txt 2>&1
echo finished > logs\probe\done.flag
