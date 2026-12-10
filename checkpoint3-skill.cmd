@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "scope=%~1"
if not defined scope set "scope=full"
wsl.exe -d Ubuntu-24.04 -- bash scripts/checkpoint3.sh "%scope%" launch goal
