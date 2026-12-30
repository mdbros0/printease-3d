<#
Keeps PrintHub running: starts the backend, and if it ever exits (crash or not) logs the exit
code and starts it again after 10 s. Task Scheduler's own "restart on failure" only covers a task
that fails to start, not a program that dies later, so this loop is the real supervisor.
Each log line gets a timestamp; the log is UTF-8 (data\printhub.log).
Started by the "PrintHub" scheduled task (scripts\install-task.ps1).
#>
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo ".venv\Scripts\python.exe"
$log = Join-Path $repo "data\printhub.log"
Set-Location $repo
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"

function Write-Log([string]$line) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $line" | Out-File -FilePath $log -Append -Encoding utf8
}

$out = Join-Path $repo "data\printhub.out"

# A server that was stopped from outside (Stop-ScheduledTask, a kill) can leave its multiprocessing
# workers behind, and one of them keeps printhub.out open, so the next start crashed at once with
# exit code 1 (an HTTP 502 for the app). Stop leftover PrintHub servers and orphaned workers first.
function Stop-Leftovers {
    # an older supervisor that outlived Stop-ScheduledTask would fight this one over the port
    $me = Get-CimInstance Win32_Process -Filter "ProcessId = $PID"
    foreach ($other in Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "run-printhub\.ps1" -and $_.ProcessId -ne $PID -and $_.CreationDate -lt $me.CreationDate }) {
        Write-Log "[supervisor] stopping older supervisor $($other.ProcessId)"
        Stop-Process -Id $other.ProcessId -Force -ErrorAction SilentlyContinue
    }
    $alive = @{}
    Get-CimInstance Win32_Process | ForEach-Object { $alive[[int]$_.ProcessId] = $true }
    foreach ($proc in Get-CimInstance Win32_Process) {
        $cmd = $proc.CommandLine
        if (-not $cmd -or $proc.ProcessId -eq $PID) { continue }
        $server = $cmd -match "printhub serve"
        $orphan = ($cmd -match "multiprocessing\.spawn" -or $cmd -match "multiprocessing\.resource_tracker") `
            -and ($cmd -match "orcaslicer-mcp|Python312|printhub") -and -not $alive.ContainsKey([int]$proc.ParentProcessId)
        if ($server -or $orphan) {
            Write-Log "[supervisor] stopping leftover process $($proc.ProcessId)"
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
}

while ($true) {
    Stop-Leftovers
    Start-Sleep -Seconds 1
    $out = Join-Path $repo "data\printhub.out"
    Remove-Item $out -ErrorAction SilentlyContinue
    if (Test-Path $out) { $out = Join-Path $repo "data\printhub.$PID.$([int](Get-Date -UFormat %s)).out" }   # still locked: use a fresh file
    Write-Log "[supervisor] starting PrintHub"
    # Wait on the server process itself, not on its output pipe: a leftover child (for example a
    # slicer or ffmpeg process) can keep a pipe open after the server dies, which used to leave this
    # loop hanging with nothing running. The server writes to a file; this loop copies new lines into
    # the timestamped log until the process exits.
    $p = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"`"$py`" -m printhub serve > `"$out`" 2>&1`"" `
        -WindowStyle Hidden -PassThru
    $fs = $null; $rd = $null
    while ($true) {
        if (-not $rd -and (Test-Path $out)) {
            try {
                $fs = [System.IO.FileStream]::new($out, "Open", "Read", "ReadWrite,Delete")
                $rd = [System.IO.StreamReader]::new($fs, [System.Text.Encoding]::UTF8)
            } catch { }
        }
        if ($rd) { while ($null -ne ($line = $rd.ReadLine())) { Write-Log $line } }
        if ($p.HasExited) {
            if ($rd) { while ($null -ne ($line = $rd.ReadLine())) { Write-Log $line } }
            break
        }
        Start-Sleep -Milliseconds 500
    }
    if ($rd) { $rd.Dispose() }
    if ($fs) { $fs.Dispose() }
    $code = $p.ExitCode
    # anything the server left behind is stopped so the next start can bind the port
    taskkill /PID $p.Id /T /F 2>$null | Out-Null
    Write-Log "[supervisor] PrintHub exited with code $code; restarting in 10 s"
    Start-Sleep -Seconds 10
}
