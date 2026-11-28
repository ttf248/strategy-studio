@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Python is selected by the active environment or an explicit external override.
if not defined PYTHON_EXE set "PYTHON_EXE=python"
"%PYTHON_EXE%" "%~dp0tools\start_production.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo Production startup failed. Check the message and .run\production logs.
    if "%~1"=="" pause
)
endlocal & exit /b %EXIT_CODE%
