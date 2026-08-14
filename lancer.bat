@echo off
REM Lance Dofus Auto-Focus. Cree l'environnement Python au premier demarrage.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Premier demarrage : installation de l'environnement Python...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo.
        echo Python 3 est introuvable. Installe-le depuis https://www.python.org/downloads/
        echo en cochant "Add Python to PATH", puis relance ce fichier.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

".venv\Scripts\python.exe" -m dofus_focus %*
if errorlevel 1 pause
