@echo off
setlocal EnableExtensions

cd /d "%~dp0"
set "REPO_ROOT=%~dp0"
set "WAIT_FOR_KEY=1"
if /I "%~1"=="--ci" set "WAIT_FOR_KEY=0"

if defined PYTHON_EXE goto :python_selected
if defined VIRTUAL_ENV (
    set "PYTHON_EXE=%VIRTUAL_ENV%\Scripts\python.exe"
    goto :python_selected
)
if defined CONDA_PREFIX (
    set "PYTHON_EXE=%CONDA_PREFIX%\python.exe"
    goto :python_selected
)
for /d %%D in ("%~dp0*") do (
    if exist "%%~fD\pyvenv.cfg" (
        if defined PYTHON_EXE (
            echo Error: Multiple project Python environments were found. Set PYTHON_EXE.
            goto :failed
        )
        set "PYTHON_EXE=%%~fD\Scripts\python.exe"
    )
)
if not defined PYTHON_EXE set "PYTHON_EXE=python.exe"

:python_selected
where npm.cmd >nul 2>&1
if errorlevel 1 (
    echo Error: npm.cmd was not found in PATH.
    goto :failed
)

echo [1/3] Installing backend dependencies...
"%PYTHON_EXE%" -m pip install -r "%REPO_ROOT%requirements.txt"
if errorlevel 1 (
    set "EXIT_CODE=%ERRORLEVEL%"
    goto :failed
)

echo [2/3] Checking backend Python sources...
"%PYTHON_EXE%" -m compileall -q "%REPO_ROOT%strategy_studio" "%REPO_ROOT%strategy_studio_cli.py" "%REPO_ROOT%strategy_studio_server.py"
if errorlevel 1 (
    set "EXIT_CODE=%ERRORLEVEL%"
    goto :failed
)

echo [3/3] Installing frontend dependencies...
pushd "%REPO_ROOT%frontend"
call npm.cmd ci
set "EXIT_CODE=%ERRORLEVEL%"
popd
if not "%EXIT_CODE%"=="0" goto :failed

echo Building frontend...
pushd "%REPO_ROOT%frontend"
call npm.cmd run build
set "EXIT_CODE=%ERRORLEVEL%"
popd
if not "%EXIT_CODE%"=="0" goto :failed

if not "%WAIT_FOR_KEY%"=="0" goto :build_complete
echo Building the portable ZIP...
"%PYTHON_EXE%" "%REPO_ROOT%tools\build_windows_portable.py"
if errorlevel 1 (
    set "EXIT_CODE=%ERRORLEVEL%"
    goto :failed
)
"%PYTHON_EXE%" "%REPO_ROOT%tools\verify_windows_portable.py" "%REPO_ROOT%dist\strategy-studio-windows-x64.zip"
if errorlevel 1 (
    set "EXIT_CODE=%ERRORLEVEL%"
    goto :failed
)

:build_complete
echo.
echo Build completed successfully.
echo Frontend output: %REPO_ROOT%frontend\.next
if "%WAIT_FOR_KEY%"=="0" echo Bundle: %REPO_ROOT%dist\strategy-studio-windows-x64.zip
if "%WAIT_FOR_KEY%"=="1" pause
endlocal & exit /b 0

:failed
if "%EXIT_CODE%"=="" set "EXIT_CODE=1"
echo.
echo Build failed with exit code %EXIT_CODE%.
if "%WAIT_FOR_KEY%"=="1" pause
endlocal & exit /b %EXIT_CODE%
