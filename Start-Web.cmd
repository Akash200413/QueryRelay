@echo off
cd /d "%~dp0"
set LOCAL_WORKBOOK=1
start "" /b "..\.venv\Scripts\python.exe" -c "import time,webbrowser;time.sleep(3);webbrowser.open('http://127.0.0.1:8765')"
"..\.venv\Scripts\python.exe" -m uvicorn api:app --host 127.0.0.1 --port 8765 --no-access-log
if errorlevel 1 pause
