@echo off
call "%~dp0_env.bat"
title FIZZY quick start
echo ===== FIZZY one-computer quick start =====
%PY% --version >nul 2>nul
if errorlevel 1 goto nopy
if exist fizzyhash.dll goto built
where gcc >nul 2>nul
if errorlevel 1 goto nogcc
echo Building the miner, first time only...
gcc -O3 -shared -o fizzyhash.dll fizzyhash.c
if errorlevel 1 goto fail
:built
%PY% -I "%~dp0fizzy_verify.py"
if errorlevel 1 goto tampered
if not exist wallet.json %PY% fizzy_wallet.py new
for /f %%a in ('%PY% fizzy_wallet.py address') do set ADDR=%%a
echo Your address: %ADDR%
start "FIZZY node" cmd /k %PY% fizzy_node.py
timeout /t 4 >nul
start "FIZZY miner" cmd /k %PY% fizzy_miner.py --address %ADDR%
timeout /t 2 >nul
start "" http://localhost:8645/
echo.
echo Node and miner are running in their own windows. Close those windows to stop.
echo To start over from block 0, close them and delete the fizzy_data folder.
pause
exit /b 0

:nopy
echo Python was not found.
echo Install Python 3.12 from python.org and tick Add python.exe to PATH, then run this again.
pause
exit /b 1

:nogcc
echo The gcc compiler was not found.
echo 1. Install MSYS2 from msys2.org
echo 2. Open the MSYS2 MINGW64 window and run:  pacman -S mingw-w64-x86_64-gcc
echo 3. Run START_HERE.bat again. It finds C:\msys64 by itself.
pause
exit /b 1

:tampered
echo Program files do not match the release. Do not mine until you know why.
pause
exit /b 1

:fail
echo BUILD FAILED. Send me the lines above.
pause
exit /b 1
