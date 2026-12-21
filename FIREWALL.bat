@echo off
rem Opens TCP ports 8645 (FIZZY node) and 8655 (FIZZY pool) in Windows Firewall. Asks for administrator rights once.
net session >nul 2>nul
if errorlevel 1 (
  powershell -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b 0
)
netsh advfirewall firewall delete rule name="FIZZY node 8645" >nul 2>nul
netsh advfirewall firewall add rule name="FIZZY node 8645" dir=in action=allow protocol=TCP localport=8645
netsh advfirewall firewall delete rule name="FIZZY pool 8655" >nul 2>nul
netsh advfirewall firewall add rule name="FIZZY pool 8655" dir=in action=allow protocol=TCP localport=8655
echo.
echo Windows Firewall now allows FIZZY on port 8645 (node) and 8655 (pool).
pause
