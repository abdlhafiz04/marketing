@echo off
setlocal EnableDelayedExpansion
title MarketMind Duo Face Launcher
cd /d "%~dp0"

echo ==============================================================
echo   MarketMind Duo Face - YH Retail Intelligence Platform
echo   One-Click Windows Launcher
echo ==============================================================
echo.

REM 1. Detect compatible Python 3.10+ installation
set "PY_CMD="
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
    if !ERRORLEVEL!==0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
        if !ERRORLEVEL!==0 set "PY_CMD=python"
    )
)
if not defined PY_CMD (
    where python3 >nul 2>&1
    if %ERRORLEVEL%==0 (
        python3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
        if !ERRORLEVEL!==0 set "PY_CMD=python3"
    )
)

if not defined PY_CMD (
    echo [ERROR] Python 3.10 or newer was not found on this computer.
    echo         Please install Python 3.10+ from https://www.python.org/downloads/
    echo         and check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)
echo [OK] Using Python command: %PY_CMD%

REM 2. Create isolated virtual environment if needed
if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Creating isolated virtual environment (.venv)...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment .venv.
        echo         Ensure Python venv support is installed and you have write access.
        echo.
        pause
        exit /b 1
    )
    echo [OK] Virtual environment created.
)

set "VENV_PY=.venv\Scripts\python.exe"

REM 3. Check required dependencies and install missing ones automatically
echo [INFO] Checking required dependencies...
"%VENV_PY%" -c "import flask, werkzeug, pandas, numpy, matplotlib, seaborn, sklearn, openpyxl, reportlab, arabic_reshaper, bidi" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing missing dependencies from requirements.txt...
    "%VENV_PY%" -m pip install --upgrade pip
    if errorlevel 1 (
        echo [WARNING] Could not upgrade pip; continuing with existing pip...
    )
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [ERROR] Dependency installation failed.
        echo         Please check your internet connection and try double-clicking again.
        echo.
        pause
        exit /b 1
    )
    echo [OK] Dependencies installed successfully.
) else (
    echo [OK] All required dependencies are already installed.
)

REM 4. Ensure instance folders exist (never deletes existing data)
if not exist "instance" mkdir "instance"
if not exist "instance\uploads" mkdir "instance\uploads"
if not exist "instance\processed" mkdir "instance\processed"

REM 5. Start MarketMind via runall.py (initializes DB v4, seeds default admin, finds free port, opens browser)
echo.
echo [INFO] Launching MarketMind Duo Face...
"%VENV_PY%" runall.py
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] MarketMind exited with error code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
