@echo off
title Medical Record Scanner - Dynamic Mode
color 0A
cls

:: Check if a file was actually dropped
if "%~1"=="" (
    echo ==================================================
    echo      ERROR: NO FILE DETECTED
    echo ==================================================
    echo.
    echo Please DRAG AND DROP a PDF file onto this icon
    echo to start the scan.
    echo.
    pause
    exit
)

echo ==================================================
echo      GERMANOTTA ^& SHILLINGLAW - MEDICAL SCANNER     
echo ==================================================
echo.
echo Target File: "%~n1"
echo.

:: We use 'python' instead of 'py' since 'py' isn't in your PATH
python medical_scanner_dynamic.py "%~1"

:: Keep window open so you can see the results
echo.
echo Scan Complete.
pause