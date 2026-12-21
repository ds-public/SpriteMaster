@echo off
setlocal
rem Use the project environment first, then python on PATH.
set "SM_PYTHON="
call :try "%~dp0.venv315\Scripts\python.exe"
call :try "%~dp0.venv\Scripts\python.exe"
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python 2^>nul') do call :try "%%P"
if not defined SM_PYTHON goto not_found

rem pythonw.exe has no console, so only the SpriteMaster window stays on the taskbar.
for %%P in ("%SM_PYTHON%") do set "SM_WINDOW=%%~dpPpythonw.exe"
if not exist "%SM_WINDOW%" set "SM_WINDOW=%SM_PYTHON%"
start "" "%SM_WINDOW%" "%~dp0spritemaster_gui.py" %*
exit /b 0

:try
if defined SM_PYTHON exit /b 0
if not exist "%~1" exit /b 0
"%~1" -I -c "import sys; sys.exit(sys.version_info < (3, 15))" >nul 2>&1
if not errorlevel 1 set "SM_PYTHON=%~1"
exit /b 0

:not_found
echo WARNING: Python 3.15 or later was not found. Run setup.bat first.
call "%~dp0spritemaster.cmd" version
pause
exit /b 9009
