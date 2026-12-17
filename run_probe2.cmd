@echo off
cd /d "%~dp0"
if exist logs\probe\done2.flag del logs\probe\done2.flag
call .venv\Scripts\activate.bat
if exist store_groq_key.cmd (
  call store_groq_key.cmd > logs\probe\groq_store.txt 2>&1
  del store_groq_key.cmd
)
python -m scripts.probe2 > logs\probe\console2.txt 2>&1
echo finished > logs\probe\done2.flag
