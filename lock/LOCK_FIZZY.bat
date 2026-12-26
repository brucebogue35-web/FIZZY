@echo off
title FIZZY - LOCK program files
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0lock_fizzy.ps1"
pause
