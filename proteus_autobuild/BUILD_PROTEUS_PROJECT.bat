@echo off
setlocal enabledelayedexpansion
title IUT EEE 4308 - Proteus 8 Auto-Builder
cd /d "%~dp0"

echo ============================================================
echo   IUT EEE 4308 8-bit BCD Calculator - Proteus Auto-Builder
echo ============================================================
echo.

set "PYCMD="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>&1
    if !errorlevel!==0 set "PYCMD=py -3"
)
if not defined PYCMD (
    where python >nul 2>&1
    if !errorlevel!==0 (
        python -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>&1
        if !errorlevel!==0 set "PYCMD=python"
    )
)

if not defined PYCMD (
    echo [ERROR] Python 3.9+ was not found on PATH.
    echo Please install Python 3 from https://www.python.org/downloads/
    echo ^(Check "Add python.exe to PATH" during installation.^)
    echo.
    pause
    exit /b 1
)

echo Using Python: %PYCMD%
echo.
echo Generating Proteus 8 projects in "%~dp0output" ...
echo.
%PYCMD% "%~dp0build_proteus.py" --target all
if %errorlevel% neq 0 (
    echo.
    echo [FAILED] Build stopped. Running library diagnostic to help fix the issue:
    echo.
    %PYCMD% "%~dp0build_proteus.py" --inspect-libs
    echo.
    pause
    exit /b 1
)

echo.
echo [DONE] All projects generated successfully in "%~dp0output":
echo   - PhaseA_Simulation.pdsprj
echo   - PhaseA_PCB_Ready.pdsprj
echo   - Full_Calculator_ABC_Simulation.pdsprj
echo.
echo Opening PhaseA_Simulation.pdsprj in Proteus 8 Professional...
if exist "%~dp0output\PhaseA_Simulation.pdsprj" (
    start "" "%~dp0output\PhaseA_Simulation.pdsprj"
)
echo.
echo Optional: to generate standalone Sheet 1..4 testbenches, run:
echo   %PYCMD% build_proteus.py --target sheets
echo.
pause
