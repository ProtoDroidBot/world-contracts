@echo off
setlocal
if not "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ElysianToolSuite\Bootstrap.ps1" %*
  exit /b
)
:menu
cls
echo ============================================================
echo              ELYSIAN EVE / FRONTIER TOOL SUITE
echo ============================================================
echo.
echo   1. Merge and Import    - merge FSD, edit, or open an importer
echo   2. FSD Workbench       - inspect, edit, diff and verify FSD
echo   3. Item Forge          - clone and author native custom items
echo   4. Serenity Importer   - audit/import Serenity ships and SOF
echo   5. EVE Online Importer - plan and import indexed client resources
echo   6. NPC Dogma Workbench - review and edit NPC attributes/effects
echo   7. Clean for shipping  - remove generated tool state safely
echo   0. Exit
echo.
set "choice="
set /p "choice=Choose a tool: "
if "%choice%"=="1" (
  call "%~dp0ElysianMergeImport\Launch-Elysian-Merge-Import.bat"
  goto :eof
)
if "%choice%"=="2" (
  call "%~dp0ElysianFSD\Launch-Elysian-FSD.bat"
  goto :eof
)
if "%choice%"=="3" (
  call "%~dp0ElysianItemForge\Launch-Elysian-Item-Forge.bat"
  goto :eof
)
if "%choice%"=="4" (
  call "%~dp0SerenityImporter\Launch-Serenity-Importer.bat"
  goto :eof
)
if "%choice%"=="5" (
  call "%~dp0Launch-EveOnline-Importer.bat"
  goto :eof
)
if "%choice%"=="6" (
  call "%~dp0ElysianNpcDogma\Launch-Elysian-NPC-Dogma.bat"
  goto :eof
)
if "%choice%"=="7" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ElysianToolSuite\Clean-For-Shipping.ps1"
  goto menu
)
if "%choice%"=="0" exit /b 0
goto menu
