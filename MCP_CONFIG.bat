@echo off
setlocal EnableExtensions
rem Prints the MCP client settings for this PC and opens them in Notepad.
rem It does NOT edit config.toml; copy the text yourself.
cd /d "%~dp0"
set "REPO=%~dp0"
if not exist "%REPO%.venv\Scripts\python.exe" (
  echo [FAIL] .venv not found. Run INSTALL.bat first.
  if not defined LONG_STUDIO_NOPAUSE pause
  exit /b 1
)
"%REPO%.venv\Scripts\python.exe" -m studio.mcp_config
if errorlevel 1 (
  echo [FAIL] Could not build the configuration text.
  if not defined LONG_STUDIO_NOPAUSE pause
  exit /b 1
)
if not defined LONG_STUDIO_NOPAUSE start "" notepad.exe "%REPO%mcp_config.txt"
exit /b 0
