@echo off
title Fernhaven Wealth payments
cd /d "%~dp0"
start "The practice bank (made up)" /min .venv\Scripts\python.exe practice-bank\bank.py --page 8016
.venv\Scripts\python.exe -m app.main --open
if errorlevel 1 (
  echo.
  echo The app has stopped. If you did not close it yourself, the text above says why.
  pause
)
