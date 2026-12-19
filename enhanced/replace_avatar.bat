@echo off
rem Replace GTA V Enhanced peds with built avatars. Usage: replace_avatar.bat ig_davenorton player_zero ... [--dry-run]
rem No pipe on purpose: the Python process keeps its terminal, so the apt-style progress bar stays (see terminal_progress.py).
title Enhanced: troca de avatar
cd /d "%~dp0.."
set VRC2GTAV_LOG_FILE=%~dp0..\..\staging\enhanced_replace.log
python -B enhanced\replace_avatar.py %*
set CODE=%errorlevel%
>"%~dp0..\..\staging\enhanced_replace.done" echo %CODE%
echo.
if %CODE%==0 (echo Pronto.) else (echo FALHOU com o codigo %CODE%.)
timeout /t 10 /nobreak
exit /b %CODE%
