@echo off
rem Book & Royalty Tracker: one-click setup and launch on Windows.
rem First run creates a Python environment (about a minute); later runs just start.
setlocal
cd /d "%~dp0"
set PORT=8795
if defined BOOKTRACKER_PORT set PORT=%BOOKTRACKER_PORT%

rem --- Get the latest version from GitHub (skipped quietly if Git isn't installed or this isn't a Git copy)
if exist ".git" (
  where git >nul 2>nul && (
    echo Checking for updates...
    git pull --ff-only -q || echo Couldn't check for updates, so starting the version you have.
  )
)

rem --- Find Python 3
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY (
  where python >nul 2>nul && set PY=python
)
if not defined PY (
  echo.
  echo Python 3 isn't installed. Get it from https://www.python.org/downloads/
  echo During setup, tick "Add python.exe to PATH". Then run this again.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First run: creating Python environment ^(about a minute^)...
  %PY% -m venv .venv || (echo Couldn't create the Python environment. & pause & exit /b 1)
  del /q ".venv\.deps-ok" 2>nul
)
rem Reinstall packages whenever requirements.txt changes (a copy of the last one installed is kept in .venv)
fc /b requirements.txt ".venv\.deps-ok" >nul 2>nul
if errorlevel 1 (
  echo Installing packages...
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || (echo Package install failed. Scroll up for the error. & pause & exit /b 1)
  copy /y requirements.txt ".venv\.deps-ok" >nul
)

echo.
echo Book ^& Royalty Tracker -^> http://localhost:%PORT%   (leave this window open while you work)
echo.
start "" /b ".venv\Scripts\python.exe" -c "import time,webbrowser; time.sleep(4); webbrowser.open('http://localhost:%PORT%')"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
pause
