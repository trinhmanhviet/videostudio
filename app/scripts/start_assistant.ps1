param([switch]$Restart)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$repoRoot = Split-Path $root -Parent
$python = if (Test-Path 'C:\Python312\python.exe') { 'C:\Python312\python.exe' } else { (Get-Command python).Source }

$existing = Get-NetTCPConnection -State Listen -LocalPort 8880 -ErrorAction SilentlyContinue
if ($existing) {
    if (-not $Restart) {
        Write-Output "Assistant daemon already listening on 127.0.0.1:8880 (PID $($existing.OwningProcess))."
        exit 0
    }
    $procInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$($existing.OwningProcess)"
    if ($procInfo.CommandLine -notlike '*videostudio.assistant_daemon*') {
        throw "Port 8880 is not owned by videostudio.assistant_daemon; refusing to stop it."
    }
    Stop-Process -Id $existing.OwningProcess -Force
    Start-Sleep -Milliseconds 600
}

$logDir = Join-Path $repoRoot 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:NO_PROXY = '127.0.0.1,localhost'
$env:no_proxy = '127.0.0.1,localhost'

$proc = Start-Process $python `
    -ArgumentList '-m', 'videostudio.assistant_daemon' `
    -WorkingDirectory $root `
    -RedirectStandardOutput (Join-Path $logDir 'assistant.out.log') `
    -RedirectStandardError (Join-Path $logDir 'assistant.err.log') `
    -WindowStyle Hidden `
    -PassThru

Write-Output "VideoStudio Assistant Daemon started on 127.0.0.1:8880, PID $($proc.Id)."
