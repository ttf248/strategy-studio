@echo off
call "%~dp0start.bat" --profile dca-only %*
exit /b %ERRORLEVEL%
