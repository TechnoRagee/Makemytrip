@echo off
title Maps of India Local Server
echo ============================================================
echo   STARTING MAPS OF INDIA TRANSIT AGGREGATOR SERVER
echo ============================================================
echo.
echo 1. Opening http://localhost:8000 in your default browser...
start http://localhost:8000/
echo 2. Starting backend server on loopback http://127.0.0.1:8000...
echo.
python -m uvicorn flight_aggregator.api.app:app --app-dir backend/src --host 127.0.0.1 --port 8000
pause

