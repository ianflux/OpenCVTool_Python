@echo off
chcp 65001 >nul
title Setup 32-bit venv for OpenCV Tools
setlocal
cd /d "%~dp0"

echo ============================================
echo   Setup 32-bit Python venv for OpenCV Tools
echo   (Tsinghua mirror)
echo ============================================
echo.

set "PYTHON_DIR=%LOCALAPPDATA%\Programs\Python\Python310-32"
set "PYTHON_EXE=%PYTHON_DIR%\python.exe"

REM --- Step 1: ensure 32-bit Python 3.10 ---
if exist "%PYTHON_EXE%" (
    echo [1/4] Python 3.10.11 ^(32-bit^) already present.
) else (
    echo [1/4] Downloading Python 3.10.11 ^(32-bit^) from Tsinghua mirror...
    powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://mirrors.tuna.tsinghua.edu.cn/python/3.10.11/python-3.10.11.exe' -OutFile '%TEMP%\python-3.10.11.exe'"
    if errorlevel 1 (
        echo [ERROR] Download failed. Check network connection.
        pause
        exit /b 1
    )
    echo [2/4] Installing Python 3.10.11 ^(32-bit^) silently...
    "%TEMP%\python-3.10.11.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 TargetDir="%PYTHON_DIR%"
    if not exist "%PYTHON_EXE%" (
        echo [ERROR] Install failed. Try running this script as current user only.
        pause
        exit /b 1
    )
)

echo [3/4] Creating 32-bit virtual environment venv32...
if exist "venv32\Scripts\python.exe" (
    echo   venv32 already exists, skip.
) else (
    "%PYTHON_EXE%" -m venv venv32
    if errorlevel 1 (
        echo [ERROR] venv creation failed.
        pause
        exit /b 1
    )
)

echo [4/4] Installing dependencies via Tsinghua mirror...
"venv32\Scripts\python.exe" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --upgrade pip
"venv32\Scripts\python.exe" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple opencv-python pillow pytesseract pygrabber

echo.
echo ============================================
echo   DONE!
echo   Run the tool with:
echo     venv32\Scripts\python.exe main.py
echo ============================================
pause
