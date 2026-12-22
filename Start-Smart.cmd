@echo off
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
set "CRT_ENTRY=%~dp0review_team\__main__.py"
set "CRT_LAUNCH=ui"
if /i "%~1"=="--check" set "CRT_LAUNCH=demo"
set "CRT_INSTALLED=0"
set "CRT_PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"

rem Only an installed copy uses the runner bound to its verified Python.
if "%CRT_INSTALLED%"=="1" (
  "%CRT_PS%" -NoLogo -NoProfile -NonInteractive -File "%~dp0run.ps1" smart %CRT_LAUNCH%
  goto finished
)

rem A portable copy tries PATH first. The picker is only used on interactive launch.
"%CRT_PS%" -NoLogo -NoProfile -NonInteractive -STA -Command ^
  "$ErrorActionPreference='Stop';" ^
  "function Start-ReviewWindow([string]$exe) {" ^
  "  if($exe -notmatch '^[a-z]:\\'){return};" ^
  "  if($exe -match '\\Microsoft\\WindowsApps\\(python|py)\.exe$'){return};" ^
  "  try {if([IO.DriveInfo]::new([IO.Path]::GetPathRoot($exe)).DriveType -notin 'Fixed','Removable','Ram' -or -not [IO.File]::Exists($exe)){return}} catch {return};" ^
  "  $prefix=@(); if([IO.Path]::GetFileName($exe) -ieq 'py.exe'){$prefix=@('-3')};" ^
  "  try { & $exe @prefix -B -I -S -c 'import sys, tkinter; root=tkinter.Tk(); root.withdraw(); root.destroy(); sys.exit(int(sys.version_info[:2]<(3,12)))' 2>$null } catch {return};" ^
  "  if($LASTEXITCODE -ne 0){return};" ^
  "  & $exe @prefix -B -I -S -X utf8 $env:CRT_ENTRY smart $env:CRT_LAUNCH; exit $LASTEXITCODE" ^
  "};" ^
  "$list=@(Get-Command -Name py.exe,python.exe -CommandType Application -All -ErrorAction SilentlyContinue);" ^
  "foreach($c in $list){Start-ReviewWindow $c.Source};" ^
  "if($env:CRT_LAUNCH -eq 'ui'){" ^
  "  Add-Type -AssemblyName System.Windows.Forms;" ^
  "  $picker=New-Object System.Windows.Forms.OpenFileDialog;" ^
  "  $picker.Title='Select a trusted Python 3.12+ installation with Tk';" ^
  "  $picker.Filter='Python interpreter (python.exe)|python.exe';" ^
  "  $picker.RestoreDirectory=$true;" ^
  "  try {if($picker.ShowDialog() -ne 'OK'){exit 0}; $selected=$picker.FileName} finally {$picker.Dispose()};" ^
  "  if([IO.Path]::GetFileName($selected) -ieq 'python.exe'){Start-ReviewWindow $selected}" ^
  "};" ^
  "Write-Host 'Python 3.12+ with Tk is required. For a fixed interpreter, use install.ps1 -PythonExe with a trusted full path.'; exit 2"
:finished
if errorlevel 1 (
  echo See README.md for setup instructions.
  if /i not "%~1"=="--check" pause
  exit /b 1
)
endlocal
