@echo off
title Medical Scanner Launcher
echo Launching Scanner...

:: Pass the dropped file ("%~1") to the Python script
python "Medical_Scanner.py" "%~1"

:: Keep window open if it crashes
pause