@echo off
rem Starts the wildlife app for a demo: checks PostgreSQL, starts the app in a minimised window, waits until it answers
rem and opens the browser. If cloudflared is installed it also starts a tunnel with no window, prints its address and
rem copies it to the clipboard. Close it all with stop_demo.bat.
setlocal EnableExtensions
cd /d "%~dp0"
title Wildlife demo launcher

set "SERVICE=postgresql-x64-19"
set "PY=.venv\Scripts\python.exe"
set "PORT=8000"
rem the tunnel log is kept outside the repo; stop_demo.bat deletes it
set "TUNNEL_DIR=%TEMP%\kenali_demo"
set "TUNNEL_LOG=%TUNNEL_DIR%\tunnel.log"
set "WAIT_S=30"

rem 1. PostgreSQL service. "sc query" needs no administrator rights. "net start" does.
sc query %SERVICE% | find "RUNNING" >nul
if errorlevel 1 (
  echo The PostgreSQL service %SERVICE% is not running. Trying: net start %SERVICE%
  net start %SERVICE% >nul 2>&1
  sc query %SERVICE% | find "RUNNING" >nul
  if errorlevel 1 (
    echo.
    echo Could not start it. Starting a Windows service needs administrator rights.
    echo Either right-click start_demo.bat and choose "Run as administrator",
    echo or start the service yourself: press Win+R, type services.msc, find PostgreSQL, click Start.
    pause
    exit /b 1
  )
)
echo PostgreSQL service %SERVICE% is running.

rem 2. Files and settings. The app reads .env.local itself; this only checks that the lines are there.
if not exist "%PY%" (
  echo The virtual environment is missing: %PY% not found. See README.md, section Run guide.
  pause
  exit /b 1
)
if not exist ".env.local" (
  echo .env.local not found. Copy .env.local.example to .env.local and fill in the passwords.
  pause
  exit /b 1
)
set "MISSING="
for %%V in (DATABASE_URL DATABASE_URL_CONTACT DATABASE_URL_SITE_ADMIN DATABASE_URL_DEMO SECRET_KEY DEMO_MODE) do (
  findstr /b /c:"%%V=" ".env.local" >nul || (echo .env.local has no %%V= line. & set "MISSING=1")
)
findstr /c:"CHANGE_ME" ".env.local" >nul && (echo .env.local still has CHANGE_ME placeholders. & set "MISSING=1")
if defined MISSING (
  pause
  exit /b 1
)
for /f "tokens=2 delims==" %%P in ('findstr /b /c:"PORT=" ".env.local"') do set "PORT=%%P"

if not exist ".demo" mkdir ".demo"

rem 3. Start the app in a minimised window (cmd /k keeps the window, so an error can be read from the taskbar).
curl.exe -s -f -o NUL http://127.0.0.1:%PORT%/api/health && (
  echo The app already answers on port %PORT%. Not starting a second copy.
  goto :open
)
echo Starting the app in a minimised window...
powershell -NoProfile -Command "$p = Start-Process -FilePath 'cmd.exe' -ArgumentList '/k','title Wildlife demo app & %PY% app\run.py' -WorkingDirectory '%CD%' -WindowStyle Minimized -PassThru; $p.Id | Set-Content -Encoding ascii '.demo\app.pid'"

rem 4. Wait until /api/health answers (up to 90 seconds; loading the model takes a few seconds).
set /a TRIES=0
:wait
curl.exe -s -f -o NUL http://127.0.0.1:%PORT%/api/health && goto :up
set /a TRIES+=1
if %TRIES% geq 90 goto :timeout
timeout /t 1 /nobreak >nul
goto :wait

:timeout
echo.
echo The app did not answer within 90 seconds. Restore the minimised window "Wildlife demo app" from the
echo taskbar to read the error, for example a missing app\model\r50_ft40_s42\weights.pt (see README.md, section Model weights).
pause
exit /b 1

:up
echo The app answers. Health check:
curl.exe -s http://127.0.0.1:%PORT%/api/health
echo.

:open
start "" "http://127.0.0.1:%PORT%"
echo Opened http://127.0.0.1:%PORT% in the browser.
echo Presenter page, this laptop only, shows exact locations: http://127.0.0.1:%PORT%/demo/live
echo Admin pages: http://127.0.0.1:%PORT%/admin

rem 5. Cloudflare tunnel, started by itself when cloudflared is installed. No window; the output goes to TUNNEL_LOG.
where cloudflared >nul 2>&1
if errorlevel 1 (
  echo.
  echo cloudflared is not on the PATH, so no tunnel was started.
  goto :done
)
echo.
set "TPID="
if exist ".demo\tunnel.pid" set /p TPID=<".demo\tunnel.pid"
if defined TPID (
  tasklist /FI "PID eq %TPID%" /FI "IMAGENAME eq cloudflared.exe" 2>nul | find "cloudflared.exe" >nul && (
    echo A tunnel from an earlier start is still running. Keeping it.
    set "TUNNEL_UP=1"
    goto :tunnelwait
  )
)
del ".demo\tunnel.pid" 2>nul
if not exist "%TUNNEL_DIR%" mkdir "%TUNNEL_DIR%"
del "%TUNNEL_LOG%" 2>nul
echo cloudflared found: starting the tunnel by itself, with no window.
set "TUNNEL_UP=1"
powershell -NoProfile -Command "$p = Start-Process -FilePath 'cloudflared' -ArgumentList 'tunnel --url http://127.0.0.1:%PORT% --logfile \"%TUNNEL_LOG%\"' -WindowStyle Hidden -PassThru; $p.Id | Set-Content -Encoding ascii '.demo\tunnel.pid'"

:tunnelwait
echo Waiting up to %WAIT_S% seconds for the tunnel address...
powershell -NoProfile -Command "$log = '%TUNNEL_LOG%'; $u = $null; $gone = $false; $tp = $null; if (Test-Path '.demo\tunnel.pid') { $tp = [int](Get-Content '.demo\tunnel.pid' | Select-Object -First 1) }; for ($i = 0; $i -lt %WAIT_S% -and -not $u; $i++) { if (Test-Path $log) { $m = [regex]::Match([string](Get-Content $log -Raw -ErrorAction SilentlyContinue), 'https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com'); if ($m.Success) { $u = $m.Value; break } }; if ($tp -and -not (Get-Process -Id $tp -ErrorAction SilentlyContinue)) { $gone = $true; break }; Start-Sleep 1 }; if ($u) { $label = 'Tunnel address (copied to the clipboard):'; try { Set-Clipboard -Value $u } catch { $label = 'Tunnel address (could not copy it to the clipboard):' }; Write-Host ''; Write-Host $label; Write-Host $u } else { if ($gone) { Write-Host 'cloudflared stopped before it gave an address.' } else { Write-Host 'No tunnel address appeared within %WAIT_S% seconds.' }; Write-Host ('Log file: ' + $log) }"
echo Anyone with that address can use the app. The /demo/live page is refused for tunnel traffic.

:done
echo.
echo Run stop_demo.bat to close the app and the tunnel. Closing this window does not stop them. The PostgreSQL service is left running.
rem the address is the last thing in the window, so it is visible without scrolling (show_link.bat prints it again)
if defined TUNNEL_UP call "%~dp0show_link.bat"
rem Started by double-click (this cmd.exe was started by explorer.exe): save the id of this window for stop_demo.bat and
rem wait here, printing nothing, so the window stays open until it is closed. From a terminal nothing is saved and
rem nothing waits, so that terminal is never touched.
del ".demo\launcher.pid" 2>nul
powershell -NoProfile -Command "$c = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $PID); $w = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $c.ParentProcessId); $x = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $w.ParentProcessId); if ($w.Name -eq 'cmd.exe' -and $x -and $x.Name -eq 'explorer.exe') { $w.ProcessId | Set-Content -Encoding ascii '.demo\launcher.pid'; exit 0 } else { exit 1 }"
if not errorlevel 1 powershell -NoProfile -Command "Start-Sleep -Seconds 2000000"
endlocal
