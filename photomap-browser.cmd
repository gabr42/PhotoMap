@echo off
rem Usage: photomap-browser ["<folder with photos>"], or drop a folder on this file.
setlocal
set "HERE=%~dp0"
set "PY=%HERE%.venv\Scripts\python.exe"
set "STAMP=%HERE%.venv\installed.txt"

if exist "%PY%" if exist "%STAMP%" (
  fc /b "%HERE%requirements.txt" "%STAMP%" >nul 2>&1 && goto run
)

echo Preparing the Python environment, this happens only once...
if not exist "%PY%" py -3 -m venv "%HERE%.venv" || goto failed
"%PY%" -m pip install --quiet --disable-pip-version-check --only-binary :all: -r "%HERE%requirements.txt" || goto failed
copy /y "%HERE%requirements.txt" "%STAMP%" >nul

:run
rem Explorer does not quote a dropped folder like R&B, and cmd then cuts the name.
rem It is still whole in cmdcmdline. After it "exit" is needed: "exit /b" would run B as a command.
setlocal EnableDelayedExpansion
set "DROPPED=!cmdcmdline:*%~nx0=!"
if defined DROPPED set "DROPPED=!DROPPED:"=!"
if defined DROPPED if "!DROPPED:~0,1!"==" " set "DROPPED=!DROPPED:~1!"
if defined DROPPED if not exist "!DROPPED!\" set "DROPPED="
if defined DROPPED (
  start "" "!HERE!.venv\Scripts\pythonw.exe" "!HERE!photomap_browser.py" "!DROPPED!"
  exit 0
)
setlocal DisableDelayedExpansion
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%photomap_browser.py" %*
exit /b 0

:failed
rem Keep the window open so the message can be read.
pause
exit /b 1
