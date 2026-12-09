@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo [FAIL] .venv not found. Run INSTALL.bat first.
  if not defined LONG_STUDIO_NOPAUSE pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m studio.capcut.draft --disable
set "RESULT=%ERRORLEVEL%"
if not defined LONG_STUDIO_NOPAUSE pause
exit /b %RESULT%
