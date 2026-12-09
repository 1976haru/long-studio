@echo off
setlocal EnableExtensions
rem Opens settings.json in Notepad (creates it from settings.example.json first if missing).
cd /d "%~dp0"
set "REPO=%~dp0"
if not exist "%REPO%settings.json" (
  copy /y "%REPO%settings.example.json" "%REPO%settings.json" >nul
  if errorlevel 1 (
    echo [FAIL] Could not create "%REPO%settings.json".
    pause
    exit /b 1
  )
  echo [OK] Created settings.json from settings.example.json
)
echo Add folders like "D:/lessons" to input_roots, save, then restart Codex or Claude Code.
start "" notepad.exe "%REPO%settings.json"
exit /b 0
