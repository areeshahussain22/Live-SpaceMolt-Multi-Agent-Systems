@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
if not exist logs mkdir logs
del /q logs\run_all.done 2>nul
call stop_workers.cmd
echo %date% %time% start > logs\run_all.started
python -m scripts.runtime start >> logs\runtime_console.log 2>&1
start "mining-worker" /min cmd /c "call .venv\Scripts\activate.bat && python -m mas.worker mining >> logs\worker_mining_console.log 2>&1"
start "trading-worker" /min cmd /c "call .venv\Scripts\activate.bat && python -m mas.worker trading >> logs\worker_trading_console.log 2>&1"
timeout /t 8 /nobreak >nul
python -m mas.coordinator %* >> logs\coordinator_console.log 2>&1
echo exit=%errorlevel% > logs\run_all.done
python -m scripts.runtime stop >> logs\runtime_console.log 2>&1
call stop_workers.cmd
