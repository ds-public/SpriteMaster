@echo off
setlocal
rem For AI. For people, use sm-gui.bat.
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PATH=%~dp0.venv\Scripts;%PATH%"
)
python -c "import sys; sys.exit(0)" >nul 2>&1
if errorlevel 1 (
    echo WARNING: python is unavailable on PATH. If .venv exists, run setup.bat again. 1>&2
    "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$ErrorActionPreference='SilentlyContinue'; $paths=@(Get-ChildItem -Path ($env:LOCALAPPDATA+'\Python\pythoncore-*\python.exe'),($env:LOCALAPPDATA+'\Programs\Python\Python*\python.exe'),($env:ProgramFiles+'\Python*\python.exe') | Select-Object -ExpandProperty FullName); if(Get-Command py.exe){$paths+=@(py list --format=exe 2>$null)}; foreach($root in 'HKCU:\Software\Python\PythonCore','HKLM:\Software\Python\PythonCore','HKLM:\Software\WOW6432Node\Python\PythonCore'){foreach($k in Get-ChildItem $root){$dir=Get-Item ($k.PSPath+'\InstallPath'); if($dir){$paths+=Join-Path ($dir.GetValue('')) 'python.exe'}}}; $latest=$paths | Where-Object {Test-Path -LiteralPath $_ -PathType Leaf} | Get-Item | Sort-Object {$_.VersionInfo.ProductVersionRaw} -Descending | Select-Object -First 1; if($latest){[Console]::Error.WriteLine('WARNING: Latest detected Python: '+$latest.FullName)}"
    exit /b 9009
)
rem -P keeps files in the current folder from being imported instead of the tool.
set "PYTHONPATH=%~dp0."
python -P -m sprite_master %*
exit /b %errorlevel%
