@echo off
title Hetty's Hideout dashboard - setup
cd /d "%~dp0"
echo.
echo  Setting up Hetty's Hideout dashboard...
echo.

rem --- find Python (Anaconda first, then the py launcher, then PATH)
set "PY="
if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\anaconda3\python.exe" set "PY=%LOCALAPPDATA%\anaconda3\python.exe"
if not defined PY for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%i"
if not defined PY for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY (
  echo  Python wasn't found. Install it from https://www.python.org/downloads/ ^(tick "Add to PATH"^), then run this again.
  pause & exit /b 1
)
echo  Using Python: %PY%
> python_path.txt echo %PY%

rem --- packages for the "now playing" card (reads Windows media controls)
echo.
echo  Installing the now-playing add-on...
"%PY%" -m pip install --user --quiet --disable-pip-version-check winrt-runtime winrt-Windows.Media.Control winrt-Windows.Storage.Streams winrt-Windows.Foundation
if errorlevel 1 echo  (Couldn't install it. Everything else still works; the music card will just stay hidden.)

rem --- start automatically when you sign in to Windows
echo.
echo  Adding the dashboard to Windows startup...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0add_to_startup.ps1"

rem --- quick check of every data source
echo.
echo  Checking data sources:
"%PY%" server.py --test
echo.
echo  Setup finished. Double-click "Start Dashboard" to put it on the screen.
pause
