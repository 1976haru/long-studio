@echo off
setlocal EnableExtensions
rem Runs the job worker in this console window. Close the window or press Ctrl+C to stop it.
cd /d "%~dp0"
set "REPO=%~dp0"
if not exist "%REPO%.venv\Scripts\python.exe" (
  echo [FAIL] .venv not found. Run INSTALL.bat first.
  pause
  exit /b 1
)
title Long Studio worker
"%REPO%.venv\Scripts\python.exe" -m studio.jobs.worker --foreground
echo Worker stopped.
if not defined LONG_STUDIO_NOPAUSE pause
