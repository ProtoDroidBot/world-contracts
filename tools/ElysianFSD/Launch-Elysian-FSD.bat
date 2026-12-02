@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\ElysianToolSuite\Bootstrap.ps1" -Tool FSD %*
if errorlevel 1 (
  echo.
  echo Elysian FSD Workbench could not start.
  pause
  exit /b 1
)
