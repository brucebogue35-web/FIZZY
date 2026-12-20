@echo off
call "%~dp0_env.bat"
title FIZZY tune
if not exist fizzyhash.dll goto nodll
echo Measuring this computer's FIZZYHASH speed, about 15 seconds...
%PY% fizzy_tune.py
pause
exit /b 0
:nodll
echo Run SETUP.bat first.
pause
exit /b 1
