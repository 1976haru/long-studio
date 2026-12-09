@echo off
setlocal EnableExtensions
rem Asks the worker to stop after the current job.
rem Use "STOP_WORKER.bat now" to cancel the current job and stop immediately.
cd /d "%~dp0"
set "REPO=%~dp0"
if not exist "%REPO%.venv\Scripts\python.exe" (
  echo [FAIL] .venv not found. Run INSTALL.bat first.
  pause
  exit /b 1
)
if /i "%~1"=="now" (
  "%REPO%.venv\Scripts\python.exe" -m studio.jobs.worker --stop --now
) else (
  "%REPO%.venv\Scripts\python.exe" -m studio.jobs.worker --stop
)
if not defined LONG_STUDIO_NOPAUSE pause
