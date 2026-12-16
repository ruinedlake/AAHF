@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo  Arknights AI Copilot - one-click setup
echo ============================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\setup.ps1"
set "CODE=%ERRORLEVEL%"
echo.
if not "%CODE%"=="0" (
  echo [FAILED] Setup failed. Check the messages above. Remove private details before sharing.
) else (
  echo [OK] Setup finished. Double-click launch-gui.cmd to start.
)
echo.
pause
endlocal
