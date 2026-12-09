@echo off
setlocal EnableExtensions
rem Runs the checks required before every push (AGENTS.md).
cd /d "%~dp0"
set "REPO=%~dp0"
set "PY=%REPO%.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [FAIL] .venv not found. Run INSTALL.bat first.
  goto :fail
)
echo [..] pytest
"%PY%" -m pytest -q
if errorlevel 1 (
  echo [FAIL] pytest failed.
  goto :fail
)
echo [..] compileall
"%PY%" -m compileall -q studio tests
if errorlevel 1 (
  echo [FAIL] compileall failed.
  goto :fail
)
echo [..] git diff --check
git -C "%REPO%." diff --check
if errorlevel 1 (
  echo [FAIL] git diff --check found whitespace problems.
  goto :fail
)
echo [OK] All checks passed.
if not defined LONG_STUDIO_NOPAUSE pause
exit /b 0
:fail
if not defined LONG_STUDIO_NOPAUSE pause
exit /b 1
