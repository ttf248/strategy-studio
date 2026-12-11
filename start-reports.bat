@echo off
call "%~dp0start.bat" --profile report-viewer %*
exit /b %ERRORLEVEL%
