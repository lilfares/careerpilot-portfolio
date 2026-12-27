@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto dependencies
where py >nul 2>&1
if errorlevel 1 goto python
py -3 -m venv .venv
if errorlevel 1 goto failed
goto dependencies
:python
where python >nul 2>&1
if errorlevel 1 goto missing
python -m venv .venv
if errorlevel 1 goto failed
:dependencies
if exist ".venv\careerpilot-ready" goto start
echo Installing dependencies (first run only)...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo ready > .venv\careerpilot-ready
:start
echo Opening CareerPilot at http://127.0.0.1:8765
.venv\Scripts\python.exe HQ2\server.py
if errorlevel 1 goto failed
exit /b 0
:missing
echo Install Python 3.11 or later from https://www.python.org/downloads/ and run this again.
pause
exit /b 1
:failed
echo Setup could not complete. Review the error above.
pause
exit /b 1
