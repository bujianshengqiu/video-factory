@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || exit /b 1
)
.venv\Scripts\python.exe -c "import main" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
echo VideoFactory http://127.0.0.1:8765
.venv\Scripts\python.exe main.py --web
pause
