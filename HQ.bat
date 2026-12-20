@echo off
call "%~dp0_env.bat"
title FIZZY HQ - keep this window open
if not exist fizzyhash.dll goto nodll
if not exist wallet.json %PY% fizzy_wallet.py new
%PY% fizzy_hq.py
pause
exit /b 0
:nodll
echo Run SETUP.bat first.
pause
exit /b 1
