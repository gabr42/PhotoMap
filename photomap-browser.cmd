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
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%photomap_browser.py" %*
exit /b 0

:failed
rem Keep the window open so the message can be read.
pause
exit /b 1
