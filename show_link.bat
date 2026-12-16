@echo off
rem Prints the current tunnel address on a line of its own and copies it to the clipboard again.
rem It reads the log that start_demo.bat made, and only if the saved tunnel process is still running.
setlocal EnableExtensions
cd /d "%~dp0"
set "TUNNEL_LOG=%TEMP%\kenali_demo\tunnel.log"
powershell -NoProfile -Command "$ok = $false; if (Test-Path '.demo\tunnel.pid') { $id = [int](Get-Content '.demo\tunnel.pid' | Select-Object -First 1); $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $id); if ($p -and $p.Name -eq 'cloudflared.exe' -and $p.CommandLine -like '*tunnel --url*') { $ok = $true } }; if (-not $ok) { Write-Host 'No tunnel is running. Start it with start_demo.bat.'; exit 1 }; $m = [regex]::Match([string](Get-Content '%TUNNEL_LOG%' -Raw -ErrorAction SilentlyContinue), 'https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com'); if (-not $m.Success) { Write-Host 'The tunnel log has no address yet. Try again in a few seconds.'; exit 1 }; $u = $m.Value; $label = 'Tunnel address (copied to the clipboard):'; try { Set-Clipboard -Value $u } catch { $label = 'Tunnel address (could not copy it to the clipboard):' }; Write-Host $label; Write-Host $u"
endlocal & exit /b %errorlevel%
