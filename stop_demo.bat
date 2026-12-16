@echo off
rem Closes the app and the tunnel that start_demo.bat started, using the process ids it saved in .demo. Only a process
rem with the expected name and command line is closed, so a reused number never closes something else.
rem If start_demo.bat held its own window open (double-click), that window is closed too, but never the window this
rem file runs in. It then deletes the saved ids and the tunnel log. PostgreSQL is left running.
setlocal EnableExtensions
cd /d "%~dp0"
set "TUNNEL_DIR=%TEMP%\kenali_demo"

call :stop tunnel cloudflared.exe "tunnel --url"
call :stop app cmd.exe "app\run.py"
call :launcher

del "%TUNNEL_DIR%\tunnel.log" 2>nul
rmdir "%TUNNEL_DIR%" 2>nul
echo Done.
endlocal
exit /b 0

rem :launcher  the window that start_demo.bat held open. Its id is saved only for a double-click.
:launcher
if not exist ".demo\launcher.pid" exit /b 0
set "LPID="
set /p LPID=<".demo\launcher.pid"
del ".demo\launcher.pid" 2>nul
echo %LPID%| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 (
  echo The saved launcher number is not valid. Nothing was closed.
  exit /b 0
)
rem exit 0: a cmd.exe whose command line mentions start_demo.bat, started by explorer.exe. exit 2: it is this window or one above it.
powershell -NoProfile -Command "$id = %LPID%; $anc = @(); $cur = $PID; for ($i = 0; $i -lt 30; $i++) { $q = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $cur); if (-not $q -or -not $q.ParentProcessId) { break }; $anc += [int]$q.ParentProcessId; $cur = $q.ParentProcessId }; if ($anc -contains $id) { exit 2 }; $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $id); if (-not $p) { exit 1 }; $par = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $p.ParentProcessId); if ($p.Name -eq 'cmd.exe' -and $p.CommandLine -like '*start_demo.bat*' -and $p.CommandLine -like '*/c*' -and $par -and $par.Name -eq 'explorer.exe') { exit 0 } else { exit 1 }"
if errorlevel 2 (
  echo The launcher window is the one this file runs in, so it was not closed.
) else if errorlevel 1 (
  echo The launcher window was already closed.
) else (
  taskkill /PID %LPID% /T /F >nul 2>&1
  echo Closed the launcher window.
)
exit /b 0

rem :stop name image text-in-the-command-line
:stop
if not exist ".demo\%1.pid" (
  echo No %1 was started by start_demo.bat.
  exit /b 0
)
set "PID="
set /p PID=<".demo\%1.pid"
del ".demo\%1.pid" 2>nul
echo %PID%| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 (
  echo The saved number for the %1 is not valid. Nothing was closed.
  exit /b 0
)
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process -Filter 'ProcessId=%PID%'; if ($p -and $p.Name -eq '%2' -and $p.CommandLine -like '*%~3*') { exit 0 } else { exit 1 }"
if errorlevel 1 (
  echo The %1 was already closed.
) else (
  taskkill /PID %PID% /T /F >nul 2>&1
  echo Closed the %1.
)
exit /b 0
