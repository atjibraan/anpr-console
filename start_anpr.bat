@echo off
REM ============================================================
REM  Quick start without building an .exe:
REM  starts the API + UI and opens the app window.
REM  Uses .venv if build_exe.bat created one, otherwise your Python.
REM ============================================================
setlocal
cd /d "%~dp0"
set "PY=python"
set "PYW=pythonw"
if exist ".venv\Scripts\pythonw.exe" (set "PY=.venv\Scripts\python.exe" & set "PYW=.venv\Scripts\pythonw.exe")

if not exist "frontend\dist\index.html" (
  echo First run: building the user interface ...
  where npm >nul 2>nul || (echo [!] Node.js is needed once to build the UI: https://nodejs.org & pause & exit /b 1)
  pushd frontend & call npm install & call npm run build & popd
)
"%PY%" -c "import webview" >nul 2>nul || (echo Installing the app window component ... & "%PY%" -m pip install pywebview)

start "" "%PYW%" "backend\desktop.py"
