@echo off
rem Starts Lisan with a console window that stays open, so error messages stay visible.
rem Use this when Lisan does not start or closes unexpectedly, and copy the text into a bug report.
setlocal
cd /d "%~dp0"
title Lisan (debug console)
if not exist ".venv\Scripts\python.exe" (
  echo Lisan is not installed yet. Double-click install.bat first.
  echo.
  pause
  exit /b 1
)
set "PATH=%~dp0tools\ffmpeg\bin;%PATH%"
set "PYTHONFAULTHANDLER=1"
echo Starting Lisan in debug mode. Keep this window open: messages and errors appear here.
echo.
".venv\Scripts\python.exe" -m lisan %*
set "RC=%ERRORLEVEL%"
echo.
echo Lisan closed with exit code %RC%.
pause
exit /b %RC%
