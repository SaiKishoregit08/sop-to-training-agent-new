@echo off
setlocal
cd /d "%~dp0"
set "VOICE_PYTHON=python"
if exist "%~dp0..\..\.venv\Scripts\python.exe" set "VOICE_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
"%VOICE_PYTHON%" -m src.voice_engine.powerpoint_replay %*
if errorlevel 1 pause
