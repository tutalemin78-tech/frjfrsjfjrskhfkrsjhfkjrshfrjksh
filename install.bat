@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 install.py %*
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python install.py %*
    ) else (
        echo Python 3.10+ was not found. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^).
        pause
        exit /b 1
    )
)
echo.
pause
