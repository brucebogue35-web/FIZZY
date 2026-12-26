@echo off
title FIZZY - UNLOCK program files
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0lock_fizzy.ps1" -Unlock
pause
