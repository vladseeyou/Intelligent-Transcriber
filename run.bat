@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python not found in PATH. Install Python 3.10+ first.
  pause
  exit /b 1
)

if not exist .venv (
  echo Creating virtual environment...
  python -m venv .venv || goto :error
)

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt || goto :error

echo.
echo QA Interview Transcriber: http://127.0.0.1:8777
echo Press Ctrl+C to stop.
echo.
python -m app.server
goto :eof

:error
echo.
echo Setup failed. Check that Python 3.10+ is installed and the network is available.
pause
exit /b 1
