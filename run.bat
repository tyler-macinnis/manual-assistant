@echo off
rem Double-click to start the Manual assistant. The first run sets up .venv.
cd /d "%~dp0"

rem Checks for streamlit, not python: an install that failed halfway must run again.
if not exist .venv\Scripts\streamlit.exe (
    echo First run: installing into .venv ...
    if not exist .venv\Scripts\python.exe python -m venv .venv || goto :fail
    .venv\Scripts\python -m pip install -e ".[ui]" || goto :fail
)

rem Streamlit opens the browser itself and picks the next free port if 8501 is taken.
rem On an error, keep the window open so it can be read.
.venv\Scripts\python -m streamlit run app.py --browser.gatherUsageStats false || pause
goto :eof

:fail
echo.
echo Setup failed. Python 3.12 or newer must be installed and on PATH.
pause