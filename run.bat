@echo off
rem Starts the Lisan window without a console. For troubleshooting use run_debug.bat instead.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Lisan is not installed yet. Double-click install.bat first.
  echo.
  pause
  exit /b 1
)
set "PATH=%~dp0tools\ffmpeg\bin;%PATH%"
start "" ".venv\Scripts\pythonw.exe" -m lisan %*
exit /b 0
