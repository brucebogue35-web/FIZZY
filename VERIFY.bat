@echo off
call "%~dp0_env.bat"
title FIZZY integrity check
%PY% fizzy_verify.py
echo.
pause
