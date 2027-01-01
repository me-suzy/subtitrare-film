@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if errorlevel 1 (
  echo Nu gasesc Python. Instaleaza-l de pe python.org si bifeaza "Add Python to PATH".
  pause
  exit /b 1
)
start "" pythonw "%~dp0subtitrare_youtube.py"
