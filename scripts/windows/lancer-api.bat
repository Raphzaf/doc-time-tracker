@echo off
chcp 65001 >nul
cd /d "%~dp0\..\.."
start "" http://localhost:8000/docs
".venv\Scripts\python.exe" -m uvicorn doctime.api:app --reload
pause
