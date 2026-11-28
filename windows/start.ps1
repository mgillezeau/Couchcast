<#
  Starts the CouchCast server (no console window) and opens the TV screen
  full-screen in Edge. Safe to run again: it won't start a second copy.
     -NoTv   start only the server
#>
param([switch]$NoTv)
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$port = 8765
if (Test-Path config.toml) {
    $m = Select-String -Path config.toml -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
    if ($m) { $port = [int]$m.Matches[0].Groups[1].Value }
}
$url = "http://localhost:$port"
$logDir = "$env:LOCALAPPDATA\CouchCast"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Test-Up {
    try { Invoke-WebRequest "$url/api/state" -UseBasicParsing -TimeoutSec 2 | Out-Null; $true } catch { $false }
}

if (-not (Test-Up)) {
    Start-Process -FilePath "$Root\.venv\Scripts\pythonw.exe" `
        -ArgumentList "-m", "couchcast", "--log-file", "`"$logDir\couchcast.log`"" `
        -WorkingDirectory $Root -WindowStyle Hidden
    for ($i = 0; $i -lt 60 -and -not (Test-Up); $i++) { Start-Sleep -Milliseconds 500 }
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
