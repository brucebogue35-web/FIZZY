@echo off
call "%~dp0_env.bat"
title FIZZY MAINNET LAUNCH
if not exist fizzyhash.dll goto nodll
echo ============================================================
echo   FIZZY MAINNET LAUNCH  -  run this ONCE, on launch day
echo ============================================================
echo Close FIZZY HQ, the node and any miners before continuing.
echo.
%PY% fizzy_launch.py
echo.
pause
exit /b 0
:nodll
echo Run SETUP.bat first.
pause
exit /b 1
