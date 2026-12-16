@echo off
setlocal
if /I "%CONDA_DEFAULT_ENV%"=="usrp" goto run
if exist "%USERPROFILE%\anaconda3\condabin\conda.bat" (
  call "%USERPROFILE%\anaconda3\condabin\conda.bat" activate usrp
) else (
  call conda activate usrp
)
if errorlevel 1 goto failed
:run
"%CONDA_PREFIX%\python.exe" "%~dp0usrp_rx.py"
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
