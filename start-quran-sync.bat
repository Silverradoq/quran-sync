@echo off
setlocal
title Quran Sync Backend

REM Double-click wrapper for start.ps1 (bypasses PowerShell ExecutionPolicy for this run only)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*

if errorlevel 1 (
    echo.
    echo Quran Sync Backend exited with an error ^(code %ERRORLEVEL%^).
    pause
)
endlocal
