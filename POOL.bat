@echo off
call "%~dp0_env.bat"
title FIZZY POOL - leave this window open
if not exist fizzyhash.dll goto nodll
%PY% -I "%~dp0fizzy_verify.py"
if errorlevel 1 goto tampered
if not exist wallet.json %PY% fizzy_wallet.py new
%PY% -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8655/pool/tip',timeout=3)" >nul 2>nul
if not errorlevel 1 goto already
echo FIZZY mining pool: other miners connect to this PC on port 8655.
echo Router: forward TCP port 8655 (pool) and 8645 (node) to this PC. Windows: run FIREWALL.bat once.
echo Blocks found by the pool pay this PC's wallet, and the pool pays its miners from it (PPLNS, 2%% tx fee per payout).
echo.
echo Starting this PC's FIZZY node (if it is not already running)...
%PY% -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8645/tip',timeout=2)" >nul 2>nul
if errorlevel 1 start "FIZZY node (for the pool)" /min %PY% fizzy_node.py --host 0.0.0.0
timeout /t 5 >nul
%PY% fizzy_pool.py --host 0.0.0.0 %*
pause
exit /b 0
:already
echo A FIZZY pool is already running on this PC (port 8655) - most likely inside FIZZY HQ ("Host my pool").
echo Not starting a second one. Use FIZZY HQ, or untick "Host my pool" there first.
pause
exit /b 0
:tampered
echo Program files do not match the release. Not starting.
pause
exit /b 1
:nodll
echo Run SETUP.bat first.
pause
exit /b 1
