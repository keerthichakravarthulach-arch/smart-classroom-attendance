@echo off
REM ===== Smart Classroom Attendance - one-time setup =====
cd /d "%~dp0"
title Smart Attendance setup
if not exist "venv\Scripts\python.exe" (
    py -3 -m venv venv 2>nul || python -m venv venv
)
if not exist "venv\Scripts\python.exe" (
    echo Python was not found. Install Python 3.10+ from python.org and tick "Add python.exe to PATH".
    pause & exit /b 1
)
set "PY=venv\Scripts\python.exe"
"%PY%" -m pip install --quiet --upgrade pip
"%PY%" -m pip install --quiet -r requirements.txt || (echo Package installation failed. & pause & exit /b 1)

REM --- datasets (optional): SCUT-HEAD .tar and mall_dataset.zip from the Downloads folder
set "TAR="
for %%F in ("%USERPROFILE%\Downloads\*.tar") do if not defined TAR set "TAR=%%~fF"
if not exist "data\scut_yolo\data.yaml" if defined TAR (
    echo Preparing the SCUT-HEAD dataset from %TAR% ...
    "%PY%" scripts\prepare_dataset.py --tar "%TAR%"
)
if not exist "data\mall_dataset" if exist "%USERPROFILE%\Downloads\mall_dataset.zip" (
    echo Unpacking the Mall dataset ...
    "%PY%" -c "import zipfile; zipfile.ZipFile(r'%USERPROFILE%\Downloads\mall_dataset.zip').extractall('data/mall_dataset')"
)
"%PY%" scripts\make_test_videos.py
echo Creating demo users, courses and six weeks of attendance ...
"%PY%" scripts\seed_demo.py --reset
echo.
echo Setup finished. Start the system with run.bat
pause
