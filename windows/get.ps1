<#
  One-line install for CouchCast. In PowerShell on the PC that's plugged
  into the TV:

      irm https://raw.githubusercontent.com/mgillezeau/couchcast/main/windows/get.ps1 | iex

  Downloads the latest release of CouchCast to %LOCALAPPDATA%\CouchCast\app
  and runs the installer. Running it again updates CouchCast and keeps your
  settings; if the new version doesn't start, the previous one is put back.
#>
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # makes downloads much faster in Windows PowerShell
$repo = "mgillezeau/couchcast"
$dest = "$env:LOCALAPPDATA\CouchCast\app"
$tmp = Join-Path $env:TEMP "couchcast-$(Get-Random)"

# The latest release; before the first release exists, the main branch.
$zipUrl = "https://github.com/$repo/archive/refs/heads/main.zip"
$what = "CouchCast"
try {
    $rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ "User-Agent" = "CouchCast" }
    if ($rel.tag_name) {
        $zipUrl = "https://github.com/$repo/archive/refs/tags/$($rel.tag_name).zip"
        $what = "CouchCast $($rel.tag_name)"
    }
} catch {}

Write-Host "Downloading $what..."
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
Invoke-WebRequest $zipUrl -OutFile "$tmp\couchcast.zip" -UseBasicParsing
Expand-Archive "$tmp\couchcast.zip" -DestinationPath $tmp -Force
$src = Get-ChildItem $tmp -Directory | Select-Object -First 1

if ((Test-Path "$dest\.venv") -and (Test-Path "$($src.FullName)\windows\update.ps1")) {
    # Already installed: update in place. Keeps your settings and installed
    # packages, needs no administrator permission, and undoes itself if the
    # new version doesn't start.
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$($src.FullName)\windows\update.ps1" `
        -Source "$($src.FullName)" -Dest $dest -Force
    $code = $LASTEXITCODE
    Remove-Item $tmp -Recurse -Force
    if ($code -eq 0) {
        Write-Host "`n  CouchCast is up to date and running." -ForegroundColor Green
    } else {
        Write-Host "`n  The update didn't work, so the previous version was put back." -ForegroundColor Yellow
        Write-Host "  Details: $env:LOCALAPPDATA\CouchCast\update.log"
    }
    return
}

if (Test-Path $dest) {
    Get-ChildItem $dest -Force | Where-Object { $_.Name -notin "config.toml", ".venv" } |
        Remove-Item -Recurse -Force
} else {
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
}
Copy-Item "$($src.FullName)\*" $dest -Recurse -Force
Remove-Item $tmp -Recurse -Force

& powershell -NoProfile -ExecutionPolicy Bypass -File "$dest\windows\install.ps1"
