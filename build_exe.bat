@echo off
cd /d "%~dp0"
echo Building SpeakOff.exe ...
echo.

set "PY=python"
where python >nul 2>nul || set "PY=py"
%PY% --version >nul 2>nul || (
  echo Python was not found. Install it from python.org first ^(tick "Add python.exe to PATH"^).
  goto end
)

%PY% -m pip install --upgrade pyinstaller miniaudio tkinterdnd2
if errorlevel 1 goto failed

%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name SpeakOff ^
  --icon speakoff.ico ^
  --add-data "speakoff.ico;." ^
  --hidden-import _miniaudio --hidden-import _cffi_backend --collect-all tkinterdnd2 ^
  --add-data "recording_script.json;." ^
  app.py
if errorlevel 1 goto failed

copy /y "dist\SpeakOff.exe" "SpeakOff.exe" >nul
echo.
echo Done: SpeakOff.exe is in this folder, next to bin, models and voices.
echo Double-click it instead of start.bat.
goto end

:failed
echo.
echo The build failed. Read the messages above.

:end
echo.
pause
