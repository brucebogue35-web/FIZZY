@echo off
call "%~dp0_env.bat"
title FIZZY miner
if not exist fizzyhash.dll goto nodll
if not exist wallet.json %PY% fizzy_wallet.py new
for /f %%a in ('%PY% fizzy_wallet.py address') do set ADDR=%%a
if exist node.txt goto havenode
set NODE=
echo Which node should this computer mine against?
echo Press Enter for this computer, or type e.g. http://192.168.1.20:8645
set /p NODE=Node:
if "%NODE%"=="" set NODE=http://127.0.0.1:8645
>node.txt echo %NODE%
:havenode
set /p NODE=<node.txt
set ALGO=rx
set AL=
set /p AL=Algorithm: 1 = RandomX rx/0, 2 = FIZZYHASH, Enter for RandomX:
if "%AL%"=="2" set ALGO=fizzy
set TH=
set T=
set /p T=Threads, Enter for standard (all CPU threads minus 2):
if not "%T%"=="" set TH=--threads %T%
echo.
echo Mining to %ADDR%
echo Node %NODE%
echo To change node, delete node.txt and start again.
echo.
%PY% fizzy_miner.py --node %NODE% --address %ADDR% --algo %ALGO% %TH%
pause
exit /b 0

:nodll
echo Run SETUP.bat first.
pause
exit /b 1
