@echo off
setlocal
pushd "%~dp0" || exit /b 1
"%~dp0runtime\python\python.exe" -X utf8 "%~dp0tools\run_windows_portable_cli.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
