@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
wsl.exe -d Ubuntu-24.04 -- bash scripts/checkpoint3.sh %1
