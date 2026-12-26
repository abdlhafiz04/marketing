@echo off
setlocal EnableDelayedExpansion
title Stop MarketMind Duo Face
cd /d "%~dp0"

echo ==============================================================
echo   Stopping MarketMind Duo Face safely...
echo ==============================================================
echo.

set "PID_FILE=instance\marketmind.pid"

if exist "%PID_FILE%" (
    set /p MM_PID=<"%PID_FILE%"
    if defined MM_PID (
        echo [INFO] Stopping MarketMind server (PID: !MM_PID!)...
        taskkill /PID !MM_PID! /T /F >nul 2>&1
        if !ERRORLEVEL!==0 (
            echo [OK] MarketMind server stopped cleanly.
        ) else (
            echo [INFO] Process !MM_PID! was already stopped.
        )
    )
    del /q "%PID_FILE%" >nul 2>&1
) else (
    echo [INFO] No active PID file found at %PID_FILE%.
    echo        If a launcher console window is still open, close it or press Ctrl+C.
)

echo.
echo [OK] Stored database and uploaded datasets were NOT modified.
echo.
timeout /t 3 >nul 2>&1
exit /b 0
