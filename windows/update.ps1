<#
  Updates CouchCast, and undoes the update if the new version doesn't start.

  Normally run for you: by CouchCast itself (phone app > Settings > Update, or
  automatically while nothing is playing), or by the one-line installer when
  CouchCast is already installed. No administrator permission is needed.

  What it does:
    1. downloads the latest release (or uses -Source / -Zip)
    2. stops CouchCast and keeps the current version in ...\CouchCast\previous
    3. puts the new version in place and installs its Python packages
    4. starts it and waits for it to answer
    5. if it doesn't answer, puts the previous version back and starts that
  The result is written to ...\CouchCast\update-status.json, and what happened
  step by step to ...\CouchCast\update.log. Your settings (config.toml), your
  library and your downloads are never touched.

      -Rollback   go back to the previous version (also: windows\rollback.ps1)
      -Force      reinstall even if this version is already installed
#>
param(
    [string]$Dest = "$env:LOCALAPPDATA\CouchCast\app",
    [string]$Tag = "",        # e.g. v1.2.0; empty = latest release
    [string]$Source = "",     # an already-unpacked copy to install
    [string]$Zip = "",        # a downloaded zip to install
    [switch]$Rollback,
    [switch]$Force,
    [switch]$NoTv             # don't open the TV screen (testing)
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$repo = "mgillezeau/couchcast"
$keep = @("config.toml", ".venv")          # never replaced or backed up
$CcHome = Split-Path -Parent $Dest
$prev = Join-Path $CcHome "previous"
$statusFile = Join-Path $CcHome "update-status.json"
$logFile = Join-Path $CcHome "update.log"
$tmp = $null

function Say($msg) {
    "$(Get-Date -Format s) $msg" | Add-Content $logFile -Encoding utf8
    Write-Host $msg
}
function Get-Version($dir) {
    if (Test-Path "$dir\VERSION") { return (Get-Content "$dir\VERSION" -Raw).Trim() }
    return "0"
}
function Get-Port {
    $port = 8765
    if (Test-Path "$Dest\config.toml") {
        $m = Select-String -Path "$Dest\config.toml" -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
        if ($m) { $port = [int]$m.Matches[0].Groups[1].Value }
    }
    return $port
}
function Clear-App($dir) {
    Get-ChildItem $dir -Force | Where-Object { $_.Name -notin $keep } | Remove-Item -Recurse -Force
}
function Copy-App($from, $to) {
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    Get-ChildItem $from -Force | Where-Object { $_.Name -notin $keep -and $_.Name -ne ".git" } |
        Copy-Item -Destination $to -Recurse -Force
}
function Stop-App {
    if (Test-Path "$Dest\windows\stop.ps1") {
        & powershell -NoProfile -ExecutionPolicy Bypass -File "$Dest\windows\stop.ps1" -KeepTv -Scoped *> $null
    }
    Start-Sleep -Seconds 1
}
function Install-Packages {
    $py = "$Dest\.venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { throw "CouchCast's Python environment is missing. Run the install line again." }
    & $py -m pip install -r "$Dest\requirements.txt" -q --disable-pip-version-check *>> $logFile
    if ($LASTEXITCODE -ne 0) { throw "Installing Python packages failed (see update.log)" }
}
function Start-App {
    # True when CouchCast is answering. start.ps1 -Quiet waits up to a minute and never shows a popup.
    $tvOpen = Get-CimInstance Win32_Process -Filter "Name = 'msedge.exe'" |
        Where-Object { $_.CommandLine -match 'edge-tv' } | Select-Object -First 1
    $startArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "$Dest\windows\start.ps1", "-Quiet")
    if ($NoTv -or $tvOpen) { $startArgs += "-NoTv" }   # the TV page reloads itself when the version changes
    & powershell @startArgs *>> $logFile
    if ($LASTEXITCODE -ne 0) { return $false }
    try { Invoke-WebRequest "http://127.0.0.1:$(Get-Port)/api/state" -UseBasicParsing -TimeoutSec 5 | Out-Null; return $true }
    catch { return $false }
}
function Write-Status($ok, $version, $extra = @{}) {
    $s = @{ ok = $ok; version = $version; at = [int][double]::Parse((Get-Date -UFormat %s)) } + $extra
    [IO.File]::WriteAllText($statusFile, ($s | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))
}
function Restore-Previous($why, $failed, $manual = $false) {
    Say "Going back to the previous version: $why"
    Stop-App
    Clear-App $Dest
    Copy-App $prev $Dest
    try { Install-Packages } catch { Say "  (packages: $_)" }
    $up = Start-App
    $old = Get-Version $Dest
    # "failed" also stops CouchCast installing that version again by itself.
    Write-Status $false $old @{ rolled_back = $true; failed = $failed; error = "$why"; running = $up; manual = [bool]$manual }
    if ($up) { Say "Back on $old and running." } else { Say "Back on $old, but it isn't answering either." }
}

New-Item -ItemType Directory -Force -Path $CcHome | Out-Null
try {
    if (-not (Test-Path $Dest)) { throw "CouchCast isn't installed at $Dest." }
    $old = Get-Version $Dest

    if ($Rollback) {
        if (-not (Test-Path "$prev\couchcast")) { throw "There's no previous version to go back to." }
        Restore-Previous "you asked to" $old $true
        exit 0
    }

    # ---- 1. get the new version
    if ($Source) {
        $src = $Source
    } else {
        $tmp = Join-Path $env:TEMP "couchcast-update-$(Get-Random)"
        New-Item -ItemType Directory -Force -Path $tmp | Out-Null
        if (-not $Zip) {
            if (-not $Tag) {
                $rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ "User-Agent" = "CouchCast" }
                $Tag = $rel.tag_name
            }
            if ($Tag.TrimStart("v") -eq $old -and -not $Force) { Say "Already up to date ($old)."; exit 0 }
            Say "Downloading CouchCast $Tag..."
            $Zip = "$tmp\couchcast.zip"
            Invoke-WebRequest "https://github.com/$repo/archive/refs/tags/$Tag.zip" -OutFile $Zip -UseBasicParsing
        }
        Expand-Archive $Zip -DestinationPath "$tmp\x" -Force
        $src = (Get-ChildItem "$tmp\x" -Directory | Select-Object -First 1).FullName
    }
    if (-not (Test-Path "$src\couchcast\__main__.py")) { throw "That download doesn't look like CouchCast." }
    $new = Get-Version $src
    if ($new -eq $old -and -not $Force) { Say "Already up to date ($old)."; exit 0 }
    Say "Updating CouchCast $old -> $new"

    # ---- 2. stop, and keep what's there
    Stop-App
    if (Test-Path $prev) { Remove-Item $prev -Recurse -Force }
    Copy-App $Dest $prev

    # ---- 3-5. swap, start, check; undo on any failure
    try {
        Clear-App $Dest
        Copy-App $src $Dest
        Install-Packages
        if (-not (Start-App)) { throw "the new version didn't start" }
        Write-Status $true $new @{ from = $old }
        Say "CouchCast $new is running."
    } catch {
        Restore-Previous "$_" $new
        exit 1
    }
} catch {
    Say "Update stopped: $_"
    if (-not (Test-Path $statusFile)) { Write-Status $false (Get-Version $Dest) @{ error = "$_" } }
    exit 1
} finally {
    if ($tmp -and (Test-Path $tmp)) { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}
