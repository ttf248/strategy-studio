@echo off
setlocal
set "ERROR_CODE=1"
pushd "%~dp0" || goto :done
rem Optional modules.env is read by the launcher. Command-line arguments override it.
"%~dp0runtime\python\python.exe" -X utf8 "%~dp0tools\start_windows_portable.py" %*
set "ERROR_CODE=%ERRORLEVEL%"
popd
:done
if not "%ERROR_CODE%"=="0" if "%~1"=="" pause
exit /b %ERROR_CODE%
