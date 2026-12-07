@echo off
chcp 65001 >nul
title Build ROI_Tool.exe

echo ============================================
echo  Building ROI_Tool.exe with PyInstaller
echo ============================================
echo.

setlocal
cd /d "%~dp0"

rem 使用 venv32（32 位，已装全部依赖）。若 venv32 不存在请先运行 setup_venv32.bat
set "PYTHON=d:\SourceTree\OpenCV Tools\venv32\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [ERROR] Python not found at:
    echo %PYTHON%
    echo Please update the PYTHON path in this batch file.
    pause
    exit /b 1
)

rem 校验构建 Python 必须为 32 位（海康 MVS 运行时需 Win32_i86 DLL）
"%PYTHON%" -c "import struct,sys; sys.exit(0 if struct.calcsize('P')*8==32 else 1)"
if errorlevel 1 (
    echo [ERROR] 构建 Python 必须是 32 位！当前不是。
    echo         海康 MVS 运行时依赖 Win32_i86 的 DLL。
    echo         请使用 32 位 Python 更新 PYTHON 路径后重试。
    pause
    exit /b 1
)

echo [1/2] Cleaning previous build...
if exist "dist\ROI_Tool.exe" del /q "dist\ROI_Tool.exe"
if exist "build" rmdir /s /q "build" >nul 2>&1

echo [2/2] Running PyInstaller...
"%PYTHON%" -m PyInstaller ROI_Tool.spec

if %ERRORLEVEL% equ 0 (
    echo.
    echo ============================================
    echo  SUCCESS! EXE generated at:
    echo  %~dp0dist\ROI_Tool.exe
    echo ============================================
) else (
    echo.
    echo [ERROR] Build failed with error code %ERRORLEVEL%
)

echo.
pause
