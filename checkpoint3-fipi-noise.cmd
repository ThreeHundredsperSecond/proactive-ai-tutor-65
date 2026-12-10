@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
python -u scripts/checkpoint3_fipi_evaluate.py %*
set "run_status=%ERRORLEVEL%"
pause
exit /b %run_status%
