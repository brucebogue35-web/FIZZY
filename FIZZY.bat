@echo off
cd /d "%~dp0"
title FIZZY
:menu
cls
echo ======== FIZZY (FZY) 2.1.0 ========
echo  1  Setup: build and self-test     (first time, each computer)
echo  2  Tune: measure this computer's speed
echo  3  Set difficulty from combined speed
echo  4  Start node
echo  5  Start miner
echo  6  Start node AND miner together
echo  7  Wallet
echo  8  Explorer in browser
echo  H  FIZZY HQ - full dashboard (mining, wallet, network, security)
echo  M  Classic mining dashboard
echo  D  Demo dashboard (fake data, colours)
echo  V  Verify program files (integrity check)
echo  S  Run as SEED NODE (public, always on)
echo  P  Run a MINING POOL (other miners join, pool pays them)
echo  L  LAUNCH MAINNET (once only)
echo  9  Quit
echo.
set C=
set /p C=Choose 1-9 or a letter:
if "%C%"=="1" call "%~dp0SETUP.bat"
if "%C%"=="2" call "%~dp0TUNE.bat"
if "%C%"=="3" call "%~dp0SETDIFF.bat"
if "%C%"=="4" start "FIZZY node" "%~dp0NODE.bat"
if "%C%"=="5" start "FIZZY miner" "%~dp0MINE.bat"
if "%C%"=="6" goto both
if "%C%"=="7" call "%~dp0WALLET.bat"
if "%C%"=="8" call "%~dp0EXPLORER.bat"
if /i "%C%"=="H" start "FIZZY HQ" "%~dp0HQ.bat"
if /i "%C%"=="M" start "FIZZY mining dashboard" "%~dp0MINEDASH.bat"
if /i "%C%"=="D" call "%~dp0DASH.bat"
if /i "%C%"=="V" call "%~dp0VERIFY.bat"
if /i "%C%"=="S" start "FIZZY seed node" "%~dp0SEEDNODE.bat"
if /i "%C%"=="P" start "FIZZY pool" "%~dp0POOL.bat"
if /i "%C%"=="L" call "%~dp0LAUNCH.bat"
if "%C%"=="9" exit /b 0
goto menu

:both
start "FIZZY node" "%~dp0NODE.bat"
echo Waiting for the node to start...
timeout /t 5 >nul
start "FIZZY miner" "%~dp0MINE.bat"
goto menu
