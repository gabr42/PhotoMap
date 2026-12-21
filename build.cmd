@echo off
rem Makes dist\PhotoMap.zip, which runs on Windows without Python.
rem Run photomap-browser.cmd once before, it prepares .venv.
setlocal
set "HERE=%~dp0"
set "PY=%HERE%.venv\Scripts\python.exe"
"%PY%" -m pip install --quiet --disable-pip-version-check --only-binary :all: -r "%HERE%requirements.txt" -r "%HERE%requirements-build.txt" || exit /b 1
"%PY%" -m PyInstaller --noconfirm --clean --log-level WARN --windowed --name PhotoMap ^
  --add-data "%HERE%browser\web;browser\web" ^
  --distpath "%HERE%dist" --workpath "%HERE%build" --specpath "%HERE%build" ^
  "%HERE%photomap_browser.py" || exit /b 1
"%PY%" "%HERE%package.py" || exit /b 1
