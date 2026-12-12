@echo off
REM ===== Smart Classroom Attendance - start the web app =====
cd /d "%~dp0"
title Smart Attendance
if not exist "venv\Scripts\python.exe" (
    echo Please run setup.bat first.
    pause & exit /b 1
)
start "" /min cmd /c "timeout /t 4 /nobreak >nul & start "" http://localhost:5000"
venv\Scripts\python.exe run.py
pause
