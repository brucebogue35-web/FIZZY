@echo off
call "%~dp0_env.bat"
title FIZZY setup
%PY% --version >nul 2>nul
if errorlevel 1 goto nopy
if exist fizzyhash.dll goto test
where gcc >nul 2>nul
if errorlevel 1 goto nogcc
echo Building the mining library...
gcc -O3 -shared -o fizzyhash.dll fizzyhash.c
if errorlevel 1 goto fail
echo.
echo Built OK.

:test
%PY% -I "%~dp0fizzy_verify.py"
echo Running the self-test, this takes a minute or two...
%PY% test_all.py
echo.
pause
exit /b 0

:nopy
echo Python was not found.
echo Install Python 3.12 from python.org and tick Add python.exe to PATH, then run SETUP.bat again.
pause
exit /b 1

:nogcc
echo The gcc compiler was not found.
echo 1. Install MSYS2 from msys2.org
echo 2. Open the MSYS2 MINGW64 window and run:  pacman -S mingw-w64-x86_64-gcc
echo 3. Run SETUP.bat again. It finds C:\msys64 by itself.
pause
exit /b 1

:fail
echo BUILD FAILED. Send me the lines above.
pause
exit /b 1
