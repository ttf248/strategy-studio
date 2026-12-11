@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Profiles: full, dca-only, signal-research, market-only, backtest-lab, report-viewer, ops-only
rem Set PROFILE or comma-separated MODULES here. MODULES overrides PROFILE.
rem NAV_SHOW_DEPS: 0 hides auto-loaded dependencies, 1 shows them in the topbar.
if not defined STRATEGY_STUDIO_PROFILE set "STRATEGY_STUDIO_PROFILE="
if not defined STRATEGY_STUDIO_MODULES set "STRATEGY_STUDIO_MODULES="
if not defined STRATEGY_STUDIO_NAV_SHOW_DEPS set "STRATEGY_STUDIO_NAV_SHOW_DEPS="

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
