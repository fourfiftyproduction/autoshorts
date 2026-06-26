@echo off
cd /d %~dp0
set PYTHONPATH=%~dp0
start "AutoShorts Backend" "%~dp0.venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
timeout /t 3 >nul
start http://127.0.0.1:8000
