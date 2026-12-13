@echo off
rem Starts the boss AFK dodger. F6 pauses/resumes, F7 quits (or close this window).
cd /d "%~dp0"
rem numpy, opencv and mss go in the "packages" folder next to this file,
rem so it works no matter which Python setup Windows picks.
if not exist "packages\mss" (
    echo Installing numpy, opencv-python and mss into "%~dp0packages"...
    python -m pip install --quiet --disable-pip-version-check --target "%~dp0packages" numpy opencv-python-headless mss
)
set "PYTHONPATH=%~dp0packages"
python boss_afk.py %*
pause
