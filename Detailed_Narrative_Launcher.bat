@echo off
title Detailed Narrative Generator
color 0A
cls

if "%~1"=="" (
    echo ==================================================
    echo      ERROR: NO FILE DETECTED
    echo ==================================================
    echo.
    echo Please DRAG AND DROP a PDF file onto this icon.
    echo.
    pause
    exit
)

echo ==================================================
echo      GERMANOTTA ^& SHILLINGLAW - NARRATIVE ENGINE     
echo ==================================================
echo.
echo Processing: "%~n1"
echo.

python detailed_narrative.py "%~1"

echo.
pause