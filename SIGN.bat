@echo off
call "%~dp0_env.bat"
title FIZZY - sign this release
echo Signs MANIFEST.sha256 with your wallet so everyone can check this release came from you.
echo Type your wallet password when asked.
echo If the program files are locked, run lock\UNLOCK_FIZZY.bat first and LOCK_FIZZY.bat again after.
echo.
%PY% -I "%~dp0fizzy_verify.py" --make
if errorlevel 1 goto end
%PY% -I "%~dp0fizzy_verify.py" --sign
if errorlevel 1 goto end
%PY% -I "%~dp0fizzy_verify.py"
:end
echo.
pause
