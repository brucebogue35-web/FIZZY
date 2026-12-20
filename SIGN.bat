@echo off
call "%~dp0_env.bat"
title FIZZY - sign this release
echo Signs MANIFEST.sha256 with your wallet so everyone can check this release came from you.
echo Type your wallet password when asked.
echo.
%PY% fizzy_verify.py --sign
%PY% fizzy_verify.py
echo.
pause
