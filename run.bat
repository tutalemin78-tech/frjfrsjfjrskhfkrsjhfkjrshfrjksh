@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found - running the installer first...
    call install.bat
)
".venv\Scripts\python.exe" run.py %*
if errorlevel 1 (
    echo.
    echo The application exited with an error. See logs\errors.log
    pause
)
