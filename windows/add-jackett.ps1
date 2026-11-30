<#
  Installs Jackett, which lets CouchCast search the torrent sites you choose.
  In PowerShell on the PC that's plugged into the TV:

      irm https://raw.githubusercontent.com/mgillezeau/couchcast/main/windows/add-jackett.ps1 | iex

  CouchCast connects to Jackett by itself within a minute. Then open Jackett
  (it opens in your browser at the end) and add the sites you want.
#>
param([switch]$NoBrowser)   # set when the phone app starts the install: sites are then added from the phone
$ErrorActionPreference = "Stop"

function Find-ServerConfig {
    foreach ($dir in "$env:ProgramData\Jackett", "$env:LOCALAPPDATA\Jackett", "$env:APPDATA\Jackett") {
        if (Test-Path "$dir\ServerConfig.json") { return "$dir\ServerConfig.json" }
    }
    return $null
}

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "winget isn't available. Install 'App Installer' from the Microsoft Store, then try again."
}

winget list -e --id Jackett.Jackett --source winget --accept-source-agreements *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing Jackett (Windows will ask for permission)..."
    winget install -e --id Jackett.Jackett --source winget --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "Couldn't install Jackett (winget exit code $LASTEXITCODE)" }
} else {
    Write-Host "Jackett is already installed."
}

# Make sure it's running: as a Windows service if it was installed as one,
# otherwise its tray app.
$svc = Get-Service -Name Jackett -ErrorAction SilentlyContinue
if ($svc) {
    if ($svc.Status -ne "Running") { Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "-NoProfile", "-Command", "Start-Service Jackett" }
} else {
    $tray = @("$env:ProgramData\Jackett\JackettTray.exe", "${env:ProgramFiles}\Jackett\JackettTray.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($tray -and -not (Get-Process JackettTray -ErrorAction SilentlyContinue)) { Start-Process $tray }
}

Write-Host "Waiting for Jackett to start..."
for ($i = 0; $i -lt 60; $i++) {
    if (Find-ServerConfig) {
        try { Invoke-WebRequest "http://127.0.0.1:9117/UI/Login" -UseBasicParsing -TimeoutSec 2 | Out-Null; break } catch {}
    }
    Start-Sleep -Seconds 1
}

Write-Host ""
Write-Host "  Jackett is installed. CouchCast will connect to it within a minute." -ForegroundColor Green
Write-Host "  Now add the sites you want: in the phone app under Search > Manage sources,"
Write-Host "  or with 'Add indexer' on Jackett's own page."
Write-Host ""
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:9117" }
