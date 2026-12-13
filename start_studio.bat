@echo off
REM R105-Revive Studio launcher for Windows.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [R105] Creating the virtual environment ...
    python -m venv .venv
)

".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -e ".[dev]"

echo [R105] Starting the Web Studio on http://127.0.0.1:18950
".venv\Scripts\r105.exe" studio %*
endlocal
