@echo off
rem Double-click to start the Manual assistant. The first run sets up .venv.
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo First run: installing into .venv ...
    python -m venv .venv || goto :fail
    .venv\Scripts\python -m pip install -e ".[ui]" || goto :fail
)

rem Streamlit opens the browser itself and picks the next free port if 8501 is taken.
.venv\Scripts\python -m streamlit run app.py --browser.gatherUsageStats false
goto :eof

:fail
echo.
echo Setup failed. Python 3.12 or newer must be installed and on PATH.
pause