@echo off
call "%~dp0_env.bat"
title FIZZY wallet
set NODE=http://127.0.0.1:8645
if exist node.txt set /p NODE=<node.txt

:menu
cls
echo ===== FIZZY wallet (v2 encryption) =====
%PY% fizzy_wallet.py status 2>nul
echo.
echo 1  Show my address
echo 2  Check my balance
echo 3  Send coins
echo 4  Create a new wallet (password protected)
echo 5  Encrypt / upgrade encryption of my wallet
echo 6  Make an encrypted backup
echo 7  Change password
echo 8  Sign a payment OFFLINE (cold wallet, no internet)
echo 9  Broadcast an offline-signed payment
echo 0  Back
echo.
set C=
set /p C=Choose 0-9:
if "%C%"=="1" %PY% fizzy_wallet.py address
if "%C%"=="2" %PY% fizzy_wallet.py balance --node %NODE%
if "%C%"=="3" goto send
if "%C%"=="4" %PY% fizzy_wallet.py new
if "%C%"=="5" %PY% fizzy_wallet.py encrypt
if "%C%"=="6" %PY% fizzy_wallet.py backup
if "%C%"=="7" %PY% fizzy_wallet.py passwd
if "%C%"=="8" goto sign
if "%C%"=="9" goto bcast
if "%C%"=="0" exit /b 0
echo.
pause
goto menu

:send
set TO=
set AMT=
set /p TO=Send to address:
set /p AMT=Amount in FZY:
%PY% fizzy_wallet.py send %TO% %AMT% --node %NODE%
echo.
pause
goto menu

:sign
set TO=
set AMT=
set N=
set /p TO=Send to address:
set /p AMT=Amount in FZY:
set /p N=Nonce (your current nonce + 1):
%PY% fizzy_wallet.py sign %TO% %AMT% --nonce %N%
echo.
pause
goto menu

:bcast
set F=
set /p F=Signed file name:
%PY% fizzy_wallet.py broadcast "%F%" --node %NODE%
echo.
pause
goto menu
