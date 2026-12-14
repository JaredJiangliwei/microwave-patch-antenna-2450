@echo off
setlocal
set "PY=%USERPROFILE%\anaconda3\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0e34_chat.py"
if errorlevel 1 pause
