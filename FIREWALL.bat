@echo off
rem Opens TCP port 8645 in Windows Firewall for the FIZZY node. Asks for administrator rights once.
net session >nul 2>nul
if errorlevel 1 (
  powershell -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b 0
)
netsh advfirewall firewall delete rule name="FIZZY node 8645" >nul 2>nul
netsh advfirewall firewall add rule name="FIZZY node 8645" dir=in action=allow protocol=TCP localport=8645
echo.
echo Windows Firewall now allows FIZZY on port 8645.
pause
