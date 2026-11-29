@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo [ERROR] Python not found. Install Python 3.11 or 3.12 from https://www.python.org/ and check "Add python.exe to PATH". & pause & exit /b 1)
where ffmpeg >nul 2>nul || (echo [INFO] Installing ffmpeg... & winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements)
where deno >nul 2>nul || (echo [INFO] Installing Deno - needed by yt-dlp for YouTube... & winget install --id DenoLand.Deno -e --accept-source-agreements --accept-package-agreements)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo [ERROR] pip install failed. & pause & exit /b 1)
if not exist .env copy .env.example .env >nul
echo.
echo Setup finished. Open .env with Notepad and paste your API key, then double-click start.bat
echo (If ffmpeg or deno was just installed, close this window and open a new one once.)
pause
