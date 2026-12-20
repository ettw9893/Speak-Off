@echo off
cd /d "%~dp0"
echo Building MyVoiceEngine.exe ...
echo.

set "PY=python"
where python >nul 2>nul || set "PY=py"
%PY% --version >nul 2>nul || (
  echo Python was not found. Install it from python.org first ^(tick "Add python.exe to PATH"^).
  goto end
)

%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 goto failed

%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name MyVoiceEngine ^
  --add-data "recording_script.json;." ^
  app.py
if errorlevel 1 goto failed

copy /y "dist\MyVoiceEngine.exe" "MyVoiceEngine.exe" >nul
echo.
echo Done: MyVoiceEngine.exe is in this folder, next to bin, models and voices.
echo Double-click it instead of start.bat.
goto end

:failed
echo.
echo The build failed. Read the messages above.

:end
echo.
pause
