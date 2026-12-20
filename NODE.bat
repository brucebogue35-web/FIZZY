@echo off
call "%~dp0_env.bat"
title FIZZY node
if not exist fizzyhash.dll goto nodll
set PEERS=
if exist peers.txt set /p PEERS=<peers.txt
if not "%PEERS%"=="" goto have
echo Other FIZZY nodes to connect to, for example http://192.168.1.20:8645
echo Separate several with a space. Press Enter if this is your first or only node.
set /p PEERS=Peers:
if not "%PEERS%"=="" >peers.txt echo %PEERS%
:have
echo.
echo Starting node. If Windows Firewall asks, click Allow.
echo Explorer page: http://localhost:8645/
echo To change peers later, delete peers.txt and start again.
echo.
%PY% fizzy_node.py --host 0.0.0.0 --peers %PEERS%
pause
exit /b 0

:nodll
echo Run SETUP.bat first.
pause
exit /b 1
