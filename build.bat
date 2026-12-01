@echo off
title Build V9P Updater
echo Installing build tool...
python -m pip install -r requirements.txt
echo Building exe...
python -m PyInstaller --onefile --windowed --name V9PUpdater v9p_updater.py
echo.
echo Done. Your exe is in the dist folder: dist\V9PUpdater.exe
pause
