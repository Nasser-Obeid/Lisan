@echo off
rem Lisan installer for Windows. Double-click this file.
rem It runs scripts\install.ps1 with PowerShell (execution policy bypassed for this run only).
setlocal
cd /d "%~dp0"
title Lisan installer
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="2" (
  echo Close this window, then double-click install.bat again to continue.
) else if not "%RC%"=="0" (
  echo The installer stopped because of a problem. Scroll up to read what went wrong.
  echo Help: docs\TROUBLESHOOTING.md
)
echo.
pause
exit /b %RC%
