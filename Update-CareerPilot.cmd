@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist "HQ2\server.py" (
  echo Place Update-CareerPilot.cmd in the existing CareerPilot folder, beside Start-CareerPilot.cmd.
  echo For a new install, download and extract the full ZIP from GitHub.
  pause
  exit /b 1
)
netstat -ano -p tcp | findstr /R /C:"127.0.0.1:8765 .*LISTENING" >nul
if not errorlevel 1 (
  echo Close the running CareerPilot server window first, then double-click this updater again.
  pause
  exit /b 1
)
set "STAGE=%TEMP%\CareerPilot-update-%RANDOM%-%RANDOM%"
set "BACKUP=backups\update-%RANDOM%-%RANDOM%"
mkdir "%STAGE%" || goto failed
mkdir "%BACKUP%" || goto failed
echo Downloading the latest public CareerPilot release...
curl.exe --fail --location --retry 2 --output "%STAGE%\CareerPilot.zip" "https://github.com/lilfares/careerpilot-portfolio/archive/refs/heads/main.zip"
if errorlevel 1 goto failed
tar.exe -xf "%STAGE%\CareerPilot.zip" -C "%STAGE%"
if errorlevel 1 goto failed
set "SOURCE=%STAGE%\careerpilot-portfolio-main"
if not exist "%SOURCE%\HQ2\server.py" goto failed
if not exist "%SOURCE%\HQ2\csv_contacts.py" goto failed
if not exist "%SOURCE%\requirements.txt" goto failed
if not exist "%SOURCE%\Start-CareerPilot.cmd" goto failed
echo Backing up existing project files...
robocopy "HQ2" "%BACKUP%\HQ2" /E /XD "__pycache__" /R:1 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto failed
copy /Y "Start-CareerPilot.cmd" "%BACKUP%\" >nul
if errorlevel 1 goto failed
copy /Y "requirements.txt" "%BACKUP%\" >nul
if errorlevel 1 goto failed
if exist "README.md" copy /Y "README.md" "%BACKUP%\" >nul
fc /b "requirements.txt" "%SOURCE%\requirements.txt" >nul
if errorlevel 1 if exist ".venv\careerpilot-ready" del ".venv\careerpilot-ready"
echo Installing code update; Gmail authorization and contact history are kept in LocalAppData.
robocopy "%SOURCE%\HQ2" "HQ2" /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto rollback
copy /Y "%SOURCE%\Start-CareerPilot.cmd" "." >nul
if errorlevel 1 goto rollback
copy /Y "%SOURCE%\requirements.txt" "." >nul
if errorlevel 1 goto rollback
copy /Y "%SOURCE%\README.md" "." >nul
if errorlevel 1 goto rollback
if not exist "ollama-model.txt" copy /Y "%SOURCE%\ollama-model.txt" "." >nul
rmdir /S /Q "%STAGE%"
echo Updated successfully. Backup: %BACKUP%
echo Starting CareerPilot...
call "%~dp0Start-CareerPilot.cmd"
exit /b %errorlevel%
:rollback
echo Update was incomplete. Restoring the previous code from the backup...
robocopy "%BACKUP%\HQ2" "HQ2" /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP >nul
copy /Y "%BACKUP%\Start-CareerPilot.cmd" "." >nul
copy /Y "%BACKUP%\requirements.txt" "." >nul
if exist "%BACKUP%\README.md" copy /Y "%BACKUP%\README.md" "." >nul
:failed
echo Update stopped. No Gmail authorization or contact database was changed.
echo If a backup was created, it is saved at %BACKUP%.
if defined STAGE if exist "%STAGE%" rmdir /S /Q "%STAGE%"
pause
exit /b 1
