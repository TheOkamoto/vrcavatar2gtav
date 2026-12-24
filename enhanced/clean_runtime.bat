@echo off
rem Lists the run-time data files of the Enhanced mod and, with --apply, removes them after a backup. Usage: clean_runtime.bat [--apply]
title Enhanced: limpeza dos arquivos de execucao
cd /d "%~dp0.."
python -B enhanced\clean_runtime.py %*
set CODE=%errorlevel%
echo.
if %CODE%==0 (echo Pronto.) else (echo FALHOU com o codigo %CODE%.)
timeout /t 10 /nobreak
exit /b %CODE%
