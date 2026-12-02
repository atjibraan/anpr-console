@echo off
REM ============================================================
REM  Builds "ANPR Console.exe" + a desktop shortcut (run once).
REM  Needs: Python 3.10-3.12 and Node.js (only for building).
REM ============================================================
setlocal
cd /d "%~dp0"
title Building ANPR Console

where python >nul 2>nul || (echo [!] Python not found. Install Python 3.11 from https://www.python.org/downloads/ ^(tick "Add to PATH"^) & pause & exit /b 1)
where npm >nul 2>nul || (echo [!] Node.js not found. Install the LTS version from https://nodejs.org & pause & exit /b 1)
if not exist "backend\models\best.pt" (echo [!] Copy your trained model to backend\models\best.pt first. & pause & exit /b 1)

echo.
echo [1/5] Creating a clean Python environment (.venv) ...
if not exist ".venv\Scripts\python.exe" python -m venv .venv || goto :fail
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip >nul
REM CPU build of PyTorch keeps the app ~1-1.5 GB instead of 4+ GB
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu || goto :fail
pip install -r backend\requirements.txt pywebview pyinstaller || goto :fail

echo.
echo [2/5] Building the user interface ...
pushd frontend
call npm install || (popd & goto :fail)
call npm run build || (popd & goto :fail)
popd

echo.
echo [3/5] Downloading the pretrained models so the app works offline ...
pushd backend
python -c "import anpr_engine" || (popd & goto :fail)
if exist models\cache rmdir /s /q models\cache
xcopy /e /i /y /q "%USERPROFILE%\.cache\open-image-models" "models\cache\open-image-models" >nul
xcopy /e /i /y /q "%USERPROFILE%\.cache\fast-plate-ocr" "models\cache\fast-plate-ocr" >nul

echo.
echo [4/5] Packaging the app (takes several minutes) ...
if not exist "update_pubkey.pem" (
  echo     Creating the update signing key ^(one time^) ...
  python ..\tools\release_keys.py || (popd & goto :fail)
)
pyinstaller anpr.spec --noconfirm --clean --log-level WARN || (popd & goto :fail)
popd

echo.
echo [5/5] Creating the desktop shortcut ...
set "EXE=%CD%\backend\dist\ANPR Console\ANPR Console.exe"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\ANPR Console.lnk'); $s.TargetPath='%EXE%'; $s.WorkingDirectory=(Split-Path '%EXE%'); $s.IconLocation='%EXE%'; $s.Description='ANPR Console'; $s.Save()"

echo.
echo ============================================================
echo  Done!  Double-click "ANPR Console" on your desktop.
echo  App folder: backend\dist\ANPR Console
echo  (zip that folder to give the app to another Windows PC)
echo.
echo  IMPORTANT: back up release_keys\update_private_key.pem - you need it to publish updates.
echo  Future updates: release.bat 1.4.0 "what changed"   (no reinstall needed)
echo ============================================================
pause
exit /b 0

:fail
echo.
echo [!] Build failed - scroll up for the first error.
pause
exit /b 1
