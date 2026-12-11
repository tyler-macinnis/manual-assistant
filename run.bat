@echo off
rem Double-click to start the Manual assistant. The first run sets up .venv.
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo First run: installing into .venv ...
    python -m venv .venv || goto :fail
    .venv\Scripts\python -m pip install -e ".[ui]" || goto :fail
)

rem Headless skips Streamlit's first-run email prompt, so open the browser here
rem once the server has had a moment to start.
start "" /b cmd /c "timeout /t 5 >nul & start http://localhost:8501"
.venv\Scripts\python -m streamlit run app.py --server.headless true --server.port 8501 --browser.gatherUsageStats false
goto :eof

:fail
echo.
echo Setup failed. Python 3.12 or newer must be installed and on PATH.
pause
