@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AI Auto Video Publisher
python main.py run --interval 10
pause
