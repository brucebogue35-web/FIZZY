@echo off
call "%~dp0_env.bat"
title FIZZY SEED NODE - leave this window open
if not exist fizzyhash.dll goto nodll
%PY% -I "%~dp0fizzy_verify.py"
if errorlevel 1 goto tampered
echo FIZZY seed node: other miners connect to this PC on port 8645.
echo Router: forward TCP port 8645 to this PC. Windows: run FIREWALL.bat once.
echo The node restarts by itself if it ever stops. Close this window to stop it.
echo.
:loop
%PY% fizzy_node.py --host 0.0.0.0
echo Node stopped - restarting in 5 seconds...
timeout /t 5 >nul
goto loop
:tampered
echo Program files do not match the release. Not starting.
pause
exit /b 1
:nodll
echo Run SETUP.bat first.
pause
exit /b 1
