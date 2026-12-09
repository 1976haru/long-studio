@echo off
setlocal EnableExtensions
rem Installs optional speech-to-text packages (the list is filled by stage S04).
cd /d "%~dp0"
set "REPO=%~dp0"
if not exist "%REPO%.venv\Scripts\python.exe" (
  echo [FAIL] .venv not found. Run INSTALL.bat first.
  goto :fail
)
findstr /r /v /c:"^#" /c:"^ *$" "%REPO%requirements-stt.txt" >nul 2>&1
if errorlevel 1 (
  echo [OK] Nothing to install yet. Stage S04 adds the speech-to-text packages.
  goto :done
)
"%REPO%.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%REPO%requirements-stt.txt"
if errorlevel 1 (
  echo [FAIL] pip install failed.
  goto :fail
)
echo [OK] Speech-to-text packages installed.
:done
if not defined LONG_STUDIO_NOPAUSE pause
exit /b 0
:fail
if not defined LONG_STUDIO_NOPAUSE pause
exit /b 1
