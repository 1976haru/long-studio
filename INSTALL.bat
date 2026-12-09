@echo off
setlocal EnableExtensions
rem Long Studio installer: creates .venv, installs pinned packages, runs the self check.
rem Set LONG_STUDIO_NOPAUSE=1 to skip the final pause (automation).
cd /d "%~dp0"
set "REPO=%~dp0"
set "PYLAUNCH="

py -3.12 --version >nul 2>&1
if not errorlevel 1 set "PYLAUNCH=-3.12"
if not defined PYLAUNCH (
  py -3.13 --version >nul 2>&1
  if not errorlevel 1 set "PYLAUNCH=-3.13"
)
if not defined PYLAUNCH (
  echo [FAIL] Python 3.12 or 3.13 not found. Install Python 3.12 64-bit from python.org, then run INSTALL.bat again.
  goto :fail
)
echo [..] Using Python %PYLAUNCH%

if not exist "%REPO%.venv\Scripts\python.exe" (
  echo [..] Creating virtual environment in "%REPO%.venv"
  py %PYLAUNCH% -m venv "%REPO%.venv"
  if errorlevel 1 (
    echo [FAIL] Could not create the virtual environment "%REPO%.venv".
    goto :fail
  )
)

echo [..] Installing packages
"%REPO%.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%REPO%requirements.txt" -r "%REPO%requirements-dev.txt"
if errorlevel 1 (
  echo [FAIL] pip install failed. Check the internet connection and the messages above.
  goto :fail
)

"%REPO%.venv\Scripts\python.exe" -m studio.selfcheck --register-path
if errorlevel 1 (
  echo [FAIL] Could not register the repository path in the virtual environment.
  goto :fail
)

echo [..] Running self check
"%REPO%.venv\Scripts\python.exe" -m studio.selfcheck
if errorlevel 1 (
  echo [FAIL] Self check reported problems. See the FAIL lines above.
  goto :fail
)

echo.
echo [OK] Install finished. Next: run MCP_CONFIG.bat
if not defined LONG_STUDIO_NOPAUSE pause
exit /b 0

:fail
if not defined LONG_STUDIO_NOPAUSE pause
exit /b 1
