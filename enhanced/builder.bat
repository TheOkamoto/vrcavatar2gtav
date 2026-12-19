@echo off
setlocal
set "VRC2GTAV_LAUNCH_ENHANCED=1"
call "%~dp0..\RUN_MANAGER.bat" %*
exit /b %errorlevel%
