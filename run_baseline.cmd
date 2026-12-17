@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
set MAS_FAKE=1
set MAS_NO_LLM=1
set MAS_LOGS=%~dp0logs_fake_baseline
if exist logs_fake_baseline rmdir /s /q logs_fake_baseline
mkdir logs_fake_baseline
echo --- A: hold fills with junk ore (the real game does this) > logs_fake_baseline\result.txt
python -m mas.baseline >> logs_fake_baseline\result.txt 2>&1
rmdir /s /q logs_fake_baseline\x 2>nul
set MAS_LOGS=%~dp0logs_fake_baseline_b
if exist logs_fake_baseline_b rmdir /s /q logs_fake_baseline_b
mkdir logs_fake_baseline_b
set MAS_FAKE_FAIL_ON=sell
set BASELINE_SKIP_MINE=1
echo --- B: crash between buy and sell (mining skipped) >> logs_fake_baseline\result.txt
python -m mas.baseline >> logs_fake_baseline\result.txt 2>&1
echo done > logs_fake_baseline\done.flag
