@echo off
setlocal
if not defined STRATEGY_STUDIO_MODULES set "STRATEGY_STUDIO_MODULES=market_data,symbols,indicators,signals"

set "CONFIG_FILE=%~dp0config\cli-market-signal-pipeline.example.yaml"
if exist "%~dp0Strategy-Studio-CLI.bat" goto :portable_cli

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
set "CLI_SCRIPT=%~dp0strategy_studio_cli.py"

if not exist "%CLI_SCRIPT%" (
    echo Error: CLI script was not found:
    echo        %CLI_SCRIPT%
    exit /b 1
)

if not exist "%CONFIG_FILE%" (
    echo Error: config file was not found:
    echo        %CONFIG_FILE%
    exit /b 1
)

echo Running Strategy Studio CLI...
echo Scope: all enabled pools, including Global Indices (global_indices).
echo.
"%PYTHON_EXE%" "%CLI_SCRIPT%" --config "%CONFIG_FILE%" %*
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if "%EXIT_CODE%"=="0" (
    echo CLI completed successfully.
) else (
    echo CLI failed with exit code %EXIT_CODE%.
)

exit /b %EXIT_CODE%

:ambiguous_python
echo Multiple project Python environments were found. Set PYTHON_EXE to choose one.
exit /b 1

:portable_cli
call "%~dp0Strategy-Studio-CLI.bat" --config "%CONFIG_FILE%" %*
exit /b %ERRORLEVEL%
