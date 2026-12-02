@echo off
REM ============================================================
REM  Publish an over-the-air update:   release.bat 1.4.0 "What changed"
REM  (one time first: python tools\release_keys.py  and  gh auth login)
REM ============================================================
setlocal
cd /d "%~dp0"
if "%~1"=="" (echo Usage: release.bat VERSION "release notes" & echo Example: release.bat 1.4.0 "Speed on camera preview" & exit /b 1)
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" tools\make_release.py %*
pause
