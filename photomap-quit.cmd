@echo off
rem Ends a running PhotoMap. It returns when PhotoMap has ended.
setlocal
set "HERE=%~dp0"
"%HERE%.venv\Scripts\python.exe" "%HERE%photomap_browser.py" --quit
