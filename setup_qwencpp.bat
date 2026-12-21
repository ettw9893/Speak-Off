@echo off
rem One-time setup for the small Qwen3-TTS engine (Q8_0 model, about 1 GB; Q4_K_M gave wrong output on Intel Arc).
rem   setup_qwencpp.bat           picks cuda if an NVIDIA card is found, otherwise vulkan; then downloads the model
rem   setup_qwencpp.bat cuda      builds for an NVIDIA card (needs the CUDA Toolkit)
rem   setup_qwencpp.bat vulkan    builds for Intel Arc / AMD / any graphics card (needs the Vulkan SDK)
rem   setup_qwencpp.bat cpu       builds a processor-only version (no CUDA needed)
rem   setup_qwencpp.bat models    only downloads the model (use this if you were given a ready bin\qwen folder)
cd /d "%~dp0"
set MODE=%~1
set OUT=bin\qwen
if not "%MODE%"=="" goto modeset
nvidia-smi >nul 2>&1
if errorlevel 1 goto pickvulkan
set MODE=cuda
goto modeset
:pickvulkan
set MODE=vulkan
:modeset
if /i "%MODE%"=="models" goto models

echo.
echo === Qwen3-TTS (qwentts.cpp) setup ===
echo.
if "%~1"=="" if exist "%OUT%\tts-server.exe" if exist "%OUT%\qwen-codec.exe" goto models

rem ---------- 1. check the tools ----------
git --version >nul 2>&1
if errorlevel 1 goto nogit

set VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe
if not exist "%VSWHERE%" goto novs
set VSDIR=
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set VSDIR=%%i
if not defined VSDIR goto novs
call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul
cmake --version >nul 2>&1
if errorlevel 1 goto nocmake
ninja --version >nul 2>&1
if errorlevel 1 goto nocmake

rem The CUDA installer sets CUDA_PATH; make sure nvcc can be found even if PATH was not refreshed.
if defined CUDA_PATH set PATH=%CUDA_PATH%\bin;%PATH%
set FLAGS=
if /i "%MODE%"=="vulkan" set FLAGS=-DGGML_VULKAN=ON
if /i "%MODE%"=="vulkan" if defined VULKAN_SDK set PATH=%VULKAN_SDK%\Bin;%PATH%
if /i "%MODE%"=="vulkan" glslc --version >nul 2>&1
if /i "%MODE%"=="vulkan" if errorlevel 1 goto novulkan
if /i "%MODE%"=="cuda" set FLAGS=-DGGML_CUDA=ON
if /i "%MODE%"=="cuda" nvcc --version >nul 2>&1
if /i "%MODE%"=="cuda" if errorlevel 1 goto nocuda

rem ---------- 2. get the source ----------
if exist "qwentts_src\CMakeLists.txt" goto havesrc
echo Downloading the source code...
git clone --recurse-submodules https://github.com/ServeurpersoCom/qwentts.cpp.git qwentts_src
if errorlevel 1 goto fail
:havesrc

rem ---------- 3. build (this takes a while) ----------
echo Building. This can take 10 to 30 minutes. Do not close this window.
cmake -S qwentts_src -B qwentts_src\build_%MODE% -G "Ninja Multi-Config" %FLAGS%
if errorlevel 1 goto fail
cmake --build qwentts_src\build_%MODE% --config Release -j %NUMBER_OF_PROCESSORS%
if errorlevel 1 goto fail

rem ---------- 4. copy the program ----------
set EXE=
for /r "qwentts_src\build_%MODE%" %%f in (tts-server.exe) do if exist "%%f" set EXE=%%f
if not defined EXE goto fail
if not exist "%OUT%" mkdir "%OUT%"
for %%f in ("%EXE%") do set EXEDIR=%%~dpf
copy /y "%EXEDIR%tts-server.exe" "%OUT%\" >nul
copy /y "%EXEDIR%qwen-codec.exe" "%OUT%\" >nul
if errorlevel 1 goto fail
copy /y "%EXEDIR%*.dll" "%OUT%\" >nul 2>&1
if /i not "%MODE%"=="cuda" goto copied
rem NVIDIA's runtime files, so the program also works on a PC without the CUDA toolkit
if defined CUDA_PATH copy /y "%CUDA_PATH%\bin\cudart64_*.dll" "%OUT%\" >nul 2>&1
if defined CUDA_PATH copy /y "%CUDA_PATH%\bin\cublas64_*.dll" "%OUT%\" >nul 2>&1
if defined CUDA_PATH copy /y "%CUDA_PATH%\bin\cublasLt64_*.dll" "%OUT%\" >nul 2>&1
if defined CUDA_PATH copy /y "%CUDA_PATH%\bin\x64\cudart64_*.dll" "%OUT%\" >nul 2>&1
if defined CUDA_PATH copy /y "%CUDA_PATH%\bin\x64\cublas64_*.dll" "%OUT%\" >nul 2>&1
if defined CUDA_PATH copy /y "%CUDA_PATH%\bin\x64\cublasLt64_*.dll" "%OUT%\" >nul 2>&1
:copied
echo Built: %OUT%\tts-server.exe (%MODE%)

rem ---------- 5. download the model ----------
:models
if not exist "models" mkdir "models"
call :get qwen-talker-0.6b-base-Q8_0.gguf
if errorlevel 1 goto fail
call :get qwen-tokenizer-12hz-F32.gguf
if errorlevel 1 goto fail
echo.
echo Done. Start start.bat and choose the Qwen3-TTS engine in the Voice engine box.
pause
exit /b 0

:get
if exist "models\%~1" exit /b 0
echo Downloading %~1 ...
curl.exe -L --fail -C - -o "models\%~1.part" "https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/main/%~1"
if errorlevel 1 exit /b 1
move /y "models\%~1.part" "models\%~1" >nul
exit /b 0

:nogit
echo Git is missing. Install it with:   winget install Git.Git
echo Then close this window, open a new one, and run this again.
pause
exit /b 1

:novs
echo Visual Studio Build Tools (with "Desktop development with C++") is missing.
echo Install it with:
echo   winget install Microsoft.VisualStudio.2022.BuildTools --override "--passive --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
echo Then run this again.
pause
exit /b 1

:nocmake
echo CMake or Ninja was not found. In the Visual Studio Installer, open "Modify" on Build Tools
echo and tick "C++ CMake tools for Windows". Then run this again.
pause
exit /b 1

:nocuda
echo The NVIDIA CUDA Toolkit was not found. Install it with:   winget install Nvidia.CUDA
echo Then close this window, open a new one, and run this again.
echo (Or run:  setup_qwencpp.bat cpu   to build without it. That version is slower.)
pause
exit /b 1

:novulkan
echo The Vulkan SDK was not found. Install it with:   winget install KhronosGroup.VulkanSDK
echo Then close this window, open a new one, and run this again.
pause
exit /b 1

:fail
echo.
echo Something went wrong. Copy the text above and send it to Claude.
pause
exit /b 1
