<#
  Starts the CouchCast server (no console window) and opens the TV screen
  full-screen in Edge. Safe to run again: it won't start a second copy.
  If CouchCast can't start, shows a message with the reason.
     -NoTv    start only the server
     -Quiet   never show a message window; just exit with code 1 on failure
              (the updater uses this to decide whether to undo an update)
#>
param([switch]$NoTv, [switch]$Quiet)
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$port = 8765
if (Test-Path config.toml) {
    $m = Select-String -Path config.toml -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
    if ($m) { $port = [int]$m.Matches[0].Groups[1].Value }
}
$url = "http://127.0.0.1:$port"
# Logs live next to the app folder (...\CouchCast\app -> ...\CouchCast).
$logDir = Split-Path -Parent $Root
if ((Split-Path -Leaf $logDir) -ne "CouchCast") { $logDir = "$env:LOCALAPPDATA\CouchCast" }
$log = "$logDir\couchcast.log"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Test-Up {
    try { Invoke-WebRequest "$url/api/state" -UseBasicParsing -TimeoutSec 2 | Out-Null; $true } catch { $false }
}

function Show-Problem($text) {
    if ($Quiet) { Write-Host $text; return }
    $tail = if (Test-Path $log) { (Get-Content $log -Tail 12) -join "`n" } else { "(no log yet)" }
    $msg = "$text`n`nLast lines of $log :`n`n$tail"
    (New-Object -ComObject WScript.Shell).Popup($msg, 0, "CouchCast", 16) | Out-Null
}

if (-not (Test-Up)) {
    $python = "$Root\.venv\Scripts\pythonw.exe"
    if (-not (Test-Path $python)) {
        Show-Problem "CouchCast isn't fully installed (no Python environment). Run the install line again."
        exit 1
    }
    "---- starting $(Get-Date -Format s)" | Add-Content $log
    $proc = Start-Process -FilePath $python -PassThru -WindowStyle Hidden -WorkingDirectory $Root `
        -ArgumentList "-m", "couchcast", "--log-file", "`"$log`""
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Up)) {
        if ($proc.HasExited) {
            Show-Problem "CouchCast stopped while starting (exit code $($proc.ExitCode))."
            exit 1
        }
        if ((Get-Date) -gt $deadline) {
            Show-Problem "CouchCast is taking too long to start."
            exit 1
        }
        Start-Sleep -Milliseconds 500
    }
}

if (-not $NoTv) {
    $edge = @(
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($edge) {
        # Separate profile so the kiosk window doesn't merge with normal Edge windows.
        Start-Process $edge -ArgumentList "--kiosk", "$url/tv", "--edge-kiosk-type=fullscreen",
            "--no-first-run", "--user-data-dir=`"$logDir\edge-tv`""
    } else {
        Start-Process "$url/tv"
    }
}
