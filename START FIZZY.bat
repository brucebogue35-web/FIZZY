@echo off
call "%~dp0_env.bat"
title FIZZY 2.2.0 - keep this window open (node, pool and miner run inside it)
%PY% -I "%~dp0fizzy_verify.py"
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
