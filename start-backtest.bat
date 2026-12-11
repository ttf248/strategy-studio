@echo off
call "%~dp0start.bat" --profile backtest-lab %*
exit /b %ERRORLEVEL%
