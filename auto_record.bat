@echo off
rem Hands-free recorder. Reads harvard*.txt and casual.txt in this folder.
cd /d "%~dp0"
python -c "import sounddevice, numpy" >nul 2>&1
if not errorlevel 1 goto run
echo First time only: installing the microphone helper...
python -m pip install sounddevice numpy
if errorlevel 1 goto fail

:run
python auto_recorder.py
if errorlevel 1 pause
exit /b 0

:fail
echo.
echo Could not install the helper. Send the text above to Claude.
pause
exit /b 1
