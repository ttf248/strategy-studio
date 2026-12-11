@echo off
call "%~dp0start.bat" --profile signal-research %*
exit /b %ERRORLEVEL%
