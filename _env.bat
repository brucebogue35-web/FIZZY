@echo off
rem Shared setup used by the other .bat files. Do not run directly.
cd /d "%~dp0"
if exist C:\msys64\mingw64\bin\gcc.exe set "PATH=%PATH%;C:\msys64\mingw64\bin"
set PY=python
where python >nul 2>nul
if errorlevel 1 set PY=py -3
