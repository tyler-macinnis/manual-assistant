@echo off
rem Double-click to start the Manual assistant. The first run sets up .venv.
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo First run: creating .venv ...
    python -m venv .venv || goto :fail
)
rem Every time, not only the first: an editable install picks up new code but not new
rem dependencies. When nothing is missing this takes a few seconds.
.venv\Scripts\python -m pip install -q -e . || goto :fail

rem serve opens the browser itself and takes the next free port if 8765 is taken.
rem On an error, keep the window open so it can be read.
.venv\Scripts\manual-assistant serve || pause
goto :eof

:fail
echo.
echo Setup failed. Python 3.12 or newer must be installed and on PATH.
pause
