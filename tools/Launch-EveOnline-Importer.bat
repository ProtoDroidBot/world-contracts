@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ElysianToolSuite\Bootstrap.ps1" -Tool EveOnline %*
if errorlevel 1 (
  echo.
  echo EVE Online Importer could not start.
  pause
  exit /b 1
)
