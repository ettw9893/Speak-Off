@echo off
cd /d "%~dp0"
python recorder.py
if errorlevel 1 pause
