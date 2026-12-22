@echo off
call "%~dp0_env.bat"
title FIZZY integrity check
%PY% -I "%~dp0fizzy_verify.py"
echo.
pause
