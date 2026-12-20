@echo off
call "%~dp0_env.bat"
title FIZZY mining dashboard
if not exist fizzyhash.dll goto nodll
%PY% fizzy_minedash.py
pause
exit /b 0
:nodll
echo Run SETUP.bat first.
pause
