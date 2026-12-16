@echo off
rem 重新编译根目录的 ArknightsCopilot.exe
cd /d "%~dp0.."
where gcc >nul 2>nul
if errorlevel 1 (
  echo 找不到 gcc，请安装 MinGW-w64 并将其 bin 目录加入 PATH。
  exit /b 1
)
where windres >nul 2>nul
if errorlevel 1 (
  echo 找不到 windres，请检查 MinGW-w64 的安装和 PATH 设置。
  exit /b 1
)
windres scripts\launcher.rc -O coff -o scripts\launcher.res.o || exit /b 1
gcc scripts\launcher.c scripts\launcher.res.o -O2 -mwindows -luser32 -o ArknightsCopilot.exe || exit /b 1
del scripts\launcher.res.o >nul 2>nul
echo 已生成 %CD%\ArknightsCopilot.exe
