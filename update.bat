@echo off
rem Updates Lisan: downloads the latest code (if this is a git checkout) and refreshes
rem the Python packages inside the existing .venv. Your settings and models are kept.
setlocal
cd /d "%~dp0"
title Lisan updater
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Lisan is not installed yet. Double-click install.bat first.
  goto :fail
)

echo.
echo [1] Getting the latest version
if not exist ".git" goto :nogit
where git >nul 2>nul
if errorlevel 1 (
  echo     git is not installed, so the code cannot be updated automatically.
  echo     Install it from https://git-scm.com or download the new ZIP from GitHub.
  goto :packages
)
git pull --ff-only
if errorlevel 1 (
  echo     ! git pull failed. If you changed files in this folder, undo those changes
  echo       or run "git stash", then run update.bat again.
  goto :fail
)
goto :packages

:nogit
echo     This folder is not a git checkout. To update the code, download the new ZIP
echo     from GitHub and extract it over this folder (keep the .venv folder), then run
echo     update.bat again. Refreshing the Python packages now.

:packages
echo.
echo [2] Updating Python packages
"%PY%" -m pip install --upgrade pip --disable-pip-version-check --quiet
set "REQ=requirements.txt"
set "MARK=.venv\lisan-install.txt"
if exist "%MARK%" (
  findstr /b /c:"type=full" "%MARK%" >nul 2>nul && set "REQ=requirements-full.txt"
) else (
  "%PY%" -c "import torch" >nul 2>nul && set "REQ=requirements-full.txt"
)
echo     Using %REQ%
rem The default "only-if-needed" strategy keeps the CUDA build of PyTorch that install.bat chose.
"%PY%" -m pip install --upgrade -r "%REQ%"
if errorlevel 1 (
  echo     ! Some packages could not be updated. Check your internet connection and try again.
  goto :fail
)
if exist "%MARK%" (
  findstr /b /c:"cuda_libs=1" "%MARK%" >nul 2>nul && "%PY%" -m pip install --upgrade nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
)
"%PY%" -m pip install --no-deps --quiet -e .

echo.
echo [3] Checking the system
"%PY%" -m lisan cli --check
echo.
echo Update finished.
pause
exit /b 0

:fail
echo.
echo Help: docs\TROUBLESHOOTING.md
pause
exit /b 1
