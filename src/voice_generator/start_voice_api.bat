@echo off
setlocal
cd /d "%~dp0"
set "VOICE_PYTHON=python"
if exist "%~dp0..\..\.venv\Scripts\python.exe" set "VOICE_PYTHON=%~dp0..\..\.venv\Scripts\python.exe"
"%VOICE_PYTHON%" -m uvicorn src.voice_engine.api:voice_app --host 127.0.0.1 --port 8001
