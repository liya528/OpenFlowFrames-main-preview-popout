@echo off
cd /d "%~dp0"
echo OpenFlowFrames Launcher

REM Create virtual environment if missing
if not exist venv (
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo Failed to create virtual environment. Is Python installed and on PATH?
        pause
        exit /b 1
    )
)

REM Install dependencies if missing
venv\Scripts\python.exe -c "import customtkinter, PIL, tkinterdnd2" 2>nul
if errorlevel 1 (
    echo Installing dependencies...
    venv\Scripts\python.exe -m pip install --quiet customtkinter pillow tkinterdnd2
    if errorlevel 1 (
        echo Failed to install dependencies.
        pause
        exit /b 1
    )
)

echo Launching GUI...
start "" venv\Scripts\pythonw.exe -m core
exit /b 0
