@echo off
setlocal
echo ========================================
echo   ELI5 Explainer Video Agent Launcher
echo ========================================

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed. Please install Python 3.10+ from https://python.org
    pause
    exit /b 1
)

where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [WARNING] FFmpeg not found in PATH. Videos need FFmpeg to render.
    echo Install quickly on Windows: winget install Gyan.FFmpeg
    echo.
)

if not exist ".venv" (
    echo Creating private virtual environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat
echo Installing/verifying Python packages...
pip install -q -r requirements.txt

echo Starting app at http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000
uvicorn app:app --host 127.0.0.1 --port 8000
pause
