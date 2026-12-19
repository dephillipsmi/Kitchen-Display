@echo off
REM Runs the kitchen display on a Windows PC with simulated sensors (no UNO Q needed).
REM   run_dev.bat            start (first run installs the Python packages)
REM   run_dev.bat nobrowser  start without opening the browser
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
set "PYTHONUTF8=1"

if not exist "%ROOT%\python\config.json" (
  echo python\config.json is missing. Copy python\config_template.json to python\config.json and edit it.
  pause
  exit /b 1
)

py -c "import fastapi, uvicorn, icalendar, recurring_ical_events, skyfield, holidays" 2>nul
if errorlevel 1 (
  echo Installing Python packages...
  py -m pip install -r "%ROOT%\python\requirements.txt" -r "%~dp0requirements-dev.txt"
  if errorlevel 1 (echo pip install failed & pause & exit /b 1)
)

py -c "import arduino.app_bricks.web_ui as m, sys; print('dev shim:', m.__file__)"
if errorlevel 1 (
  echo The dev shim did not load. Check that dev\arduino\app_bricks\web_ui.py exists.
  pause
  exit /b 1
)

if /i not "%~1"=="nobrowser" start "" cmd /c "timeout /t 6 /nobreak >nul & start http://localhost:7000/"

cd /d "%ROOT%\python"
echo Starting. Press Ctrl+C to stop.
py main.py
pause
