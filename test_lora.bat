@echo off
rem Speaks one sentence using a trained checkpoint. Output: lora_test.wav
cd /d "%~dp0"
set /p NAME=Voice name:
echo.
echo Saved checkpoints:
dir /b "lora_ckpt\%NAME%"
echo.
set /p STEP=Which step folder to test, e.g. step_0000100:
set /p TXT=Sentence to say:

cd voxcpm_repo
"..\env_train\Scripts\python.exe" scripts\test_voxcpm_lora_infer.py --lora_ckpt "..\lora_ckpt\%NAME%\%STEP%" --text "%TXT%" --output "..\lora_test.wav"
cd ..
echo.
echo If it worked, open lora_test.wav
pause
