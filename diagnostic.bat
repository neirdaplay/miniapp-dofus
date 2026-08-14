@echo off
REM Verifie que les fenetres Dofus peuvent etre capturees en arriere-plan.
REM A lancer avec les 8 clients ouverts, en combat de preference.
cd /d "%~dp0"
call lancer.bat --diag
pause
