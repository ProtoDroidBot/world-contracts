@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\ElysianToolSuite\Bootstrap.ps1" -Tool ItemForge %*
if errorlevel 1 (
  echo.
  echo Elysian Item Forge could not start.
  pause
  exit /b 1
)
