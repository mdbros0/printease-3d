<#
Registers PrintHub to start at logon and keep PrintHub running (run-printhub.ps1 restarts it whenever it exits).
Run once from the repo:  powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1
Remove with:             Unregister-ScheduledTask -TaskName PrintHub -Confirm:$false
#>
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv at $repo; run uv sync first" }
New-Item -ItemType Directory -Force (Join-Path $repo "data") | Out-Null
$log = Join-Path $repo "data\printhub.log"

# scripts\run-printhub.ps1 runs the venv's python directly (`python -m printhub`; `uv run` would
# try to re-sync the env, which fails while the orcaslicer MCP holds orcaslicer-mcp.exe open),
# restarts it whenever it exits, and writes timestamped UTF-8 lines to data\printhub.log.
$runner = Join-Path $repo "scripts\run-printhub.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`"" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName "PrintHub" -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "PrintHub backend for the Elegoo CC2 (loopback only; Tailscale serve exposes it)" -Force | Out-Null
Write-Host "Registered scheduled task 'PrintHub'. Start it now with: Start-ScheduledTask -TaskName PrintHub"
Write-Host "Log: $log"
