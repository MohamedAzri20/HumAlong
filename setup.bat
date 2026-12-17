@echo off
cd /d "%~dp0"
echo Setting up HumAlong...

rem --- Pick Python: python.org's "py" launcher first (3.13 is the tested version) ---
set PY=
where py >nul 2>&1 && (py -3.13 -c "" >nul 2>&1 && set "PY=py -3.13")
if not defined PY (where py >nul 2>&1 && set "PY=py -3")
if not defined PY set "PY=python"

if not exist .venv\pyvenv.cfg (
  %PY% -m venv .venv || (echo Python 3.10 or newer is needed: https://www.python.org/downloads/ & pause & exit /b 1)
)

.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install --prefer-binary -r requirements.txt || (pause & exit /b 1)
echo.
set GPU=%1
if not defined GPU set /p GPU=Use your NVIDIA GPU when Whisper writes lyrics? (y/n): 
if /i "%GPU%"=="y" .venv\Scripts\pip install --prefer-binary -r requirements-gpu.txt
if /i "%GPU%"=="gpu" .venv\Scripts\pip install --prefer-binary -r requirements-gpu.txt
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcuts.ps1"
echo.
echo Done. Open "HumAlong (source)" from your Desktop or Start menu.
pause
