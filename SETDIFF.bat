@echo off
call "%~dp0_env.bat"
title FIZZY set difficulty
echo This measures your speed and sets the starting difficulty in params.py.
echo WARNING: it deletes fizzy_data (your chain) and starts again from block 0.
echo Your wallet is NOT touched.
echo.
set OK=
set /p OK=Type YES to continue:
if not "%OK%"=="YES" exit /b 0
%PY% set_diff.py auto
%PY% -I "%~dp0fizzy_verify.py" --make
pause
exit /b 0
