@echo off
call "%~dp0_env.bat"
title FIZZY v14 - keep this window open while mining
%PY% fizzy_verify.py
if errorlevel 1 goto tampered
%PY% fizzy_import.py
if not exist wallet.json %PY% fizzy_wallet.py new
%PY% fizzy_hq.py
pause
exit /b 0
:tampered
echo.
echo Program files do not match the release. Do not mine until you know why.
pause
exit /b 1
