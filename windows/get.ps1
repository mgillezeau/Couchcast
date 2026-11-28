<#
  One-line install for CouchCast. In PowerShell on the PC that's plugged
  into the TV:

      irm https://raw.githubusercontent.com/mgillezeau/couchcast/main/windows/get.ps1 | iex

  Downloads CouchCast to %LOCALAPPDATA%\CouchCast\app and runs the
  installer. Running it again updates CouchCast and keeps your settings.
#>
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # makes downloads much faster in Windows PowerShell
$repo = "mgillezeau/couchcast"
$dest = "$env:LOCALAPPDATA\CouchCast\app"
$tmp = Join-Path $env:TEMP "couchcast-$(Get-Random)"

Write-Host "Downloading CouchCast..."
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
Invoke-WebRequest "https://github.com/$repo/archive/refs/heads/main.zip" -OutFile "$tmp\couchcast.zip" -UseBasicParsing
Expand-Archive "$tmp\couchcast.zip" -DestinationPath $tmp -Force
$src = Get-ChildItem $tmp -Directory | Select-Object -First 1

# Update in place: keep your settings and installed packages.
if (Test-Path $dest) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$dest\windows\stop.ps1" *> $null
    Get-ChildItem $dest -Force | Where-Object { $_.Name -notin "config.toml", ".venv" } |
        Remove-Item -Recurse -Force
} else {
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
}
Copy-Item "$($src.FullName)\*" $dest -Recurse -Force
Remove-Item $tmp -Recurse -Force

& powershell -NoProfile -ExecutionPolicy Bypass -File "$dest\windows\install.ps1"
