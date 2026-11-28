@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Respect an explicit interpreter or an externally activated environment first.
if defined PYTHON_EXE goto :python_selected
if defined VIRTUAL_ENV (
    set "PYTHON_EXE=%VIRTUAL_ENV%\Scripts\python.exe"
    goto :python_selected
)
if defined CONDA_PREFIX (
    set "PYTHON_EXE=%CONDA_PREFIX%\python.exe"
    goto :python_selected
)

rem Discover the environment created by the project's environment manager.
rem Use its pyvenv.cfg marker rather than binding a machine-specific path/name.
set "PROJECT_PYTHON="
for /d %%D in ("%~dp0*") do (
    if exist "%%~fD\pyvenv.cfg" (
        if defined PROJECT_PYTHON goto :ambiguous_python
        set "PROJECT_PYTHON=%%~fD\Scripts\python.exe"
    )
)
if defined PROJECT_PYTHON (
    set "PYTHON_EXE=%PROJECT_PYTHON%"
) else (
    set "PYTHON_EXE=python"
)

:python_selected
"%PYTHON_EXE%" "%~dp0tools\start_development.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
goto :finished

:ambiguous_python
echo Multiple project Python environments were found. Set PYTHON_EXE to choose one.
set "EXIT_CODE=1"

:finished
if not "%EXIT_CODE%"=="0" (
    echo.
    echo Development startup failed. See the error above and .run\development logs.
    echo Select the project Python environment or set PYTHON_EXE before retrying.
    if "%~1"=="" pause
)
endlocal & exit /b %EXIT_CODE%
