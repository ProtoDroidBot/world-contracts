@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\ElysianToolSuite\Bootstrap.ps1" -Tool Serenity %*
if errorlevel 1 (
  echo.
  echo Elysian Serenity Importer could not start.
  pause
  exit /b 1
)
