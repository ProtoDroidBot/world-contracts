@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\ElysianToolSuite\Bootstrap.ps1" -Tool MergeImport %*
if errorlevel 1 (
  echo.
  echo Elysian Merge and Import could not start.
  pause
  exit /b 1
)
