@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
set MAS_FAKE=1
set MAS_NO_LLM=1
set MAS_LOGS=%~dp0logs_fake
if exist logs_fake rmdir /s /q logs_fake
mkdir logs_fake
del /q logs\fake_test.done 2>nul
call stop_workers.cmd
if not exist logs mkdir logs
start "fake-mining" /min cmd /c "call .venv\Scripts\activate.bat && python -m mas.worker mining > logs_fake\w_mining.out 2>&1"
start "fake-trading" /min cmd /c "call .venv\Scripts\activate.bat && python -m mas.worker trading > logs_fake\w_trading.out 2>&1"
timeout /t 8 /nobreak >nul
python -m mas.coordinator --new > logs_fake\coordinator.out 2>&1
echo exit=%errorlevel% > logs\fake_test.done
call stop_workers.cmd
