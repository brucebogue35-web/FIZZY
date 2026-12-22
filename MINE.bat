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
set POOL=
if exist mine_pool.txt set /p POOL=<mine_pool.txt
if exist mine_pool.txt goto havepool
echo.
echo Solo or pool? Solo = you keep whole blocks. Pool = smaller, steadier payouts.
echo Official FIZZY pool: http://fizzycoin-cpu.ddns.net:8655
echo Press Enter for the official pool, type S for solo, or type another pool address.
set /p POOL=Pool:
if "%POOL%"=="" set POOL=http://fizzycoin-cpu.ddns.net:8655
if /i "%POOL%"=="S" set POOL=
if "%POOL%"=="" (>mine_pool.txt echo.) else (>mine_pool.txt echo %POOL%)
:havepool
set POOLARG=
if not "%POOL%"=="" set POOLARG=--pool %POOL%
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
if not "%POOLARG%"=="" echo Pool %POOL%
echo To change node or pool, delete node.txt or mine_pool.txt and start again.
echo.
%PY% fizzy_miner.py --node %NODE% --address %ADDR% --algo %ALGO% %TH% %POOLARG%
pause
exit /b 0

:nodll
echo Run SETUP.bat first.
pause
exit /b 1
