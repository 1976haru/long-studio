@echo off
setlocal EnableExtensions
rem Opens the data folder (projects, jobs, logs, exports) in Explorer.
cd /d "%~dp0"
set "REPO=%~dp0"
set "DATA=%REPO%data"
if exist "%REPO%.venv\Scripts\python.exe" (
  for /f "usebackq delims=" %%i in (`.venv\Scripts\python.exe -m studio.settings data_root`) do set "DATA=%%i"
)
if not exist "%DATA%" mkdir "%DATA%"
start "" explorer.exe "%DATA%"
exit /b 0
