@echo off
rem Trains a LoRA on your recordings.
rem Usage: train.bat Name        (normal settings)
rem        train.bat Name small  (use if you get "out of memory")
cd /d "%~dp0"
set NAME=%~1
if "%NAME%"=="" set /p NAME=Voice name:
set MODE=%~2

if not exist "env_train\Scripts\python.exe" goto nosetup
if not exist "voices\%NAME%\train\train.jsonl" goto nodata

"env_train\Scripts\python.exe" patch_train.py
if errorlevel 1 goto fail
"env_train\Scripts\python.exe" make_config.py "%NAME%" %MODE%
if errorlevel 1 goto fail

echo.
echo Training started. Close other programs that use the GPU (games, Izabela, llama-server).
echo A checkpoint is saved after every pass over your clips, in lora_ckpt\%NAME%\
echo.
cd voxcpm_repo
"..\env_train\Scripts\python.exe" scripts\train_voxcpm_finetune.py --config_path "..\train_config.yaml"
cd ..
echo.
echo Training finished or stopped. Next: test_lora.bat
pause
exit /b 0

:nosetup
echo Run setup_train.bat first.
pause
exit /b 1

:nodata
echo No training files for "%NAME%".
echo Run:  py make_manifest.py "%NAME%"
pause
exit /b 1

:fail
echo Could not write the config. Send the text above to Claude.
pause
exit /b 1
