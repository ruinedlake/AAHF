@echo off
setlocal
cd /d "%~dp0"
set "COPILOT_PYTHON=python"
if exist ".venv\Scripts\python.exe" set "COPILOT_PYTHON=.venv\Scripts\python.exe"
"%COPILOT_PYTHON%" -X utf8 -m copilot gui
if errorlevel 1 pause
