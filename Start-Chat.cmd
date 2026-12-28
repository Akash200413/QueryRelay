@echo off
cd /d "%~dp0"
"..\.venv\Scripts\python.exe" chat_local.py
if errorlevel 1 pause
