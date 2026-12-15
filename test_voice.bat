@echo off
cd /d "%~dp0"
set /p "NAME=Whose voice (the name you typed in the recorder)? "
set "V=voices\%NAME%"

for %%F in ("bin\llama-tts.exe" "models\voxcpm2-Q6_K.gguf" "models\mmproj-voxcpm2-F16.gguf" "%V%\neutral.wav") do if not exist %%F echo MISSING: %%~F && goto end

set "MODEL=-m models\voxcpm2-Q6_K.gguf -mm models\mmproj-voxcpm2-F16.gguf"
set "LINE=Hey there, this is a simple test."

echo.
echo Test 1: no direction
echo Start %time%
bin\llama-tts.exe %MODEL% --tts-speaker-file "%V%\neutral.wav" -p "%LINE%" --output "%V%\1_neutral.wav"
echo End   %time%

:end
echo.
pause
