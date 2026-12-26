@echo off
title MarketMind Full-Stack Launcher
cd /d "%~dp0"

echo Starting MarketMind Node.js backend (port 5000)...
start "MarketMind Backend" cmd /k "cd /d ""%~dp0backend"" && npm run dev"

echo Starting MarketMind Vite frontend (port 5173)...
start "MarketMind Frontend" cmd /k "cd /d ""%~dp0frontend"" && npm run dev"

echo.
echo Both servers are launching:
echo   Backend:  http://127.0.0.1:5000
echo   Frontend: http://localhost:5173
echo.
timeout /t 3 >nul
start http://localhost:5173
