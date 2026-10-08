@echo off
REM Explore Kingdom of Saudi Arabia - start the local demo server (Windows)
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
if not exist .venv (
  echo Creating a private Python environment...
  %PY% -m venv .venv || (echo. & echo Python was not found. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH". & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install -q --disable-pip-version-check -r requirements.txt
start "" http://localhost:5000
python app.py
pause
