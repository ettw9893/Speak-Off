@echo off
rem One-time setup for training. Needs Python 3.10 or 3.11 (NOT 3.12).
cd /d "%~dp0"
echo.
echo === Speak-Off training setup ===
echo.

set PYV=
py -3.11 -V >nul 2>&1
if not errorlevel 1 set PYV=3.11
if defined PYV goto havepy
py -3.10 -V >nul 2>&1
if not errorlevel 1 set PYV=3.10
if defined PYV goto havepy
echo Python 3.10 or 3.11 was not found.
echo Install Python 3.11 from python.org, tick "Add to PATH", then run this again.
pause
exit /b 1

:havepy
echo Using Python %PYV%

rem 1. Get the VoxCPM training code
if exist "voxcpm_repo\scripts\train_voxcpm_finetune.py" goto haverepo
echo Downloading VoxCPM code...
curl.exe -L -o voxcpm.zip https://github.com/OpenBMB/VoxCPM/archive/refs/heads/main.zip
if errorlevel 1 goto fail
tar -xf voxcpm.zip
if errorlevel 1 goto fail
if exist "VoxCPM-main" ren "VoxCPM-main" "voxcpm_repo"
del voxcpm.zip
if not exist "voxcpm_repo\scripts\train_voxcpm_finetune.py" goto fail
:haverepo

rem 2. Private Python environment
if exist "env_train\Scripts\python.exe" goto haveenv
echo Creating environment...
py -%PYV% -m venv env_train
if errorlevel 1 goto fail
:haveenv

echo Installing PyTorch with CUDA (big download, be patient)...
"env_train\Scripts\python.exe" -m pip install --upgrade pip
"env_train\Scripts\python.exe" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124
if errorlevel 1 goto fail

echo Installing VoxCPM and helpers...
rem The GitHub zip has no version info, so we tell pip the version ourselves.
set SETUPTOOLS_SCM_PRETEND_VERSION_FOR_VOXCPM=2.0.0
set VCS_VERSIONING_PRETEND_VERSION_FOR_VOXCPM=2.0.0
"env_train\Scripts\python.exe" -m pip install -e voxcpm_repo
if errorlevel 1 goto fail
"env_train\Scripts\python.exe" -m pip install tensorboardX argbind transformers librosa safetensors huggingface_hub pyyaml
if errorlevel 1 goto fail

rem 3. Base model (several GB)
if exist "models\VoxCPM2_hf\config.json" goto havemodel
echo Downloading the VoxCPM2 model (several GB)...
"env_train\Scripts\python.exe" -c "from huggingface_hub import snapshot_download; snapshot_download('openbmb/VoxCPM2', local_dir='models/VoxCPM2_hf')"
if errorlevel 1 goto fail
:havemodel

echo.
echo Checking the GPU is visible to PyTorch...
"env_train\Scripts\python.exe" -c "import torch; print('CUDA available:', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NO GPU FOUND')"
echo.
echo Setup finished. Next: train.bat
pause
exit /b 0

:fail
echo.
echo Something went wrong. Copy the text above and send it to Claude.
pause
exit /b 1
