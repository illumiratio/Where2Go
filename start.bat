@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "web\data\cities\shanghai\graph.bin" (
  echo Local binary data (*.bin^) not found. Downloading from GitHub Releases...
  python scripts\download_data.py
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
echo Starting Where2Go local server at http://127.0.0.1:8000 ...
echo Press Ctrl+C to stop.
start "" "http://127.0.0.1:8000"
python -m http.server 8000 --directory web
