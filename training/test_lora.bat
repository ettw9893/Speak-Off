@echo off
rem Makes test clips from every checkpoint. Results: lora_tests\YourName\
cd /d "%~dp0"
set NAME=%~1
if "%NAME%"=="" set /p NAME=Voice name:
set /p TXT=Sentence to say (or just press Enter):

if not exist "env_train\Scripts\python.exe" goto nosetup
"env_train\Scripts\python.exe" test_lora.py "%NAME%" "%TXT%"
echo.
if exist "lora_tests\%NAME%" start "" "lora_tests\%NAME%"
pause
exit /b 0

:nosetup
echo Run setup_train.bat first.
pause
exit /b 1
