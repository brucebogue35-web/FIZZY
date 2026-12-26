@echo off
call "%~dp0_env.bat"
title FIZZY protection report
cd /d "%~dp0"
%PY% fizzy_protect.py
echo.
pause
