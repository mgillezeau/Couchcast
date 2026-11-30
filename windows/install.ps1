<#
  CouchCast installer for Windows (built for a ROG Ally docked to a TV).

  Usually run for you by the one-line install (windows\get.ps1). To run it
  yourself from the couchcast folder:
      powershell -ExecutionPolicy Bypass -File windows\install.ps1

  Asks one question, then one Windows admin prompt. Options:
      -DownloadDir "D:\CouchCast"   where videos go (default: a microSD card
                                    if one is inserted, else Videos\CouchCast)
      -Yes                          don't ask, just install
      -NoAutostart                  don't start CouchCast when you sign in
#>
param(
    [string]$DownloadDir = "",
    [int]$Port = 8765,
    [switch]$Yes,
    [switch]$NoAutostart,
    [switch]$Elevated   # internal: the admin half of the install
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    (New-Object Security.Principal.WindowsPrincipal $id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Pick-DownloadDir {
    # Prefer a removable drive (the Ally's microSD slot) with room to spare.
    $card = Get-Volume -ErrorAction SilentlyContinue |
        Where-Object { $_.DriveType -eq "Removable" -and $_.DriveLetter -and $_.SizeRemaining -gt 20GB } |
        Sort-Object SizeRemaining -Descending | Select-Object -First 1
    if ($card) { return "$($card.DriveLetter):\CouchCast" }
    return "$env:USERPROFILE\Videos\CouchCast"
}

# ============================================================ admin half
if ($Elevated) {
    try {
        Step "Installing Python, qBittorrent and mpv"
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw "winget isn't available. Install 'App Installer' from the Microsoft Store, then try again."
        }
        # Always use winget's own catalog. If the Microsoft Store catalog is
        # also enabled and failing (e.g. a certificate error), winget otherwise
        # refuses to choose and asks for --source.
        foreach ($id in "Python.Python.3.12", "qBittorrent.qBittorrent", "shinchiro.mpv") {
            winget list -e --id $id --source winget --accept-source-agreements *> $null
            if ($LASTEXITCODE -eq 0) { Write-Host "    $id already installed"; continue }
            winget install -e --id $id --source winget --silent --accept-package-agreements --accept-source-agreements
            if ($LASTEXITCODE -ne 0) { throw "Couldn't install $id (winget exit code $LASTEXITCODE)" }
        }
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                    [Environment]::GetEnvironmentVariable("Path", "User")

        Step "Setting up CouchCast"
        if (Get-Command py -ErrorAction SilentlyContinue) { & py -3.12 -m venv .venv } else { & python -m venv .venv }
        & .venv\Scripts\python.exe -m pip install --upgrade pip -q --disable-pip-version-check
        & .venv\Scripts\python.exe -m pip install -r requirements.txt -q --disable-pip-version-check
        if ($LASTEXITCODE -ne 0) { throw "Installing CouchCast's Python packages failed" }

        if (-not (Test-Path config.toml)) {
            New-Item -ItemType Directory -Force -Path $DownloadDir | Out-Null
            $dl = $DownloadDir -replace '\\', '/'
            $text = (Get-Content config.example.toml -Raw) `
                -replace '(?m)^download_dir = .*$', "download_dir = `"$dl`"" `
                -replace '(?m)^port = .*$', "port = $Port"
            # UTF-8 without a byte-order mark
            [IO.File]::WriteAllText("$Root\config.toml", $text, (New-Object Text.UTF8Encoding $false))
        }

        # No qBittorrent setup here: CouchCast keeps a qBittorrent profile of
        # its own and sets it up each time it starts. A qBittorrent you use
        # yourself is never closed or changed.

        Step "Letting your phone connect"
        # Home networks should be Private; CouchCast is only reachable on Private ones.
        Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq "Public" } |
            Set-NetConnectionProfile -NetworkCategory Private
        $rule = "CouchCast $Port"
        if (-not (Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $Port `
                -Action Allow -Profile Private | Out-Null
        }

        Step "Keeping the PC awake while plugged in"
        powercfg /change standby-timeout-ac 0
        powercfg /change hibernate-timeout-ac 0
        Set-Content "$Root\.install-ok" "ok"
    } catch {
        Write-Host "`nSomething went wrong: $_" -ForegroundColor Red
        Set-Content "$Root\.install-ok" "$_"
        Read-Host "Press Enter to close"
    }
    exit
}

# ============================================================ your half
if (-not $DownloadDir) { $DownloadDir = Pick-DownloadDir }

Write-Host ""
Write-Host "  CouchCast will:" -ForegroundColor Cyan
Write-Host "   - install Python, qBittorrent and the mpv video player"
Write-Host "   - save videos to $DownloadDir"
Write-Host "   - set your home Wi-Fi to Private and let your phone connect to this PC"
Write-Host "   - keep this PC awake while it's plugged in, and start CouchCast when you sign in"
Write-Host ""
Write-Host "  qBittorrent is a file sharing program: what you download is also shared with"
Write-Host "  others, and what you share is your responsibility. Installing accepts that."
Write-Host ""
if (-not $Yes) {
    $answer = Read-Host "  Install? [Y/n]"
    if ($answer -and $answer -notmatch '^(y|yes)$') { Write-Host "Cancelled."; exit 1 }
}

Remove-Item "$Root\.install-ok" -ErrorAction SilentlyContinue
$elevArgs = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Elevated",
          "-DownloadDir", "`"$DownloadDir`"", "-Port", $Port)
Write-Host "`nWindows will ask for permission once. Installing (a few minutes)..."
try {
    Start-Process powershell -Verb RunAs -Wait -ArgumentList $elevArgs
} catch {
    Write-Host "Install needs that permission. Run this again and choose Yes." -ForegroundColor Red
    exit 1
}
$result = Get-Content "$Root\.install-ok" -ErrorAction SilentlyContinue
Remove-Item "$Root\.install-ok" -ErrorAction SilentlyContinue
if ($result -ne "ok") {
    Write-Host "Install didn't finish: $result" -ForegroundColor Red
    exit 1
}

# Autostart and first launch run as you, not as administrator.
if (-not $NoAutostart) {
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut("$([Environment]::GetFolderPath('Startup'))\CouchCast.lnk")
    $lnk.TargetPath = "powershell.exe"
    $lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Root\windows\start.ps1`""
    $lnk.WorkingDirectory = $Root
    $lnk.WindowStyle = 7
    $lnk.Save()
}
Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass",
    "-File", "`"$Root\windows\start.ps1`""

Write-Host ""
Write-Host "  Done! CouchCast is starting on the TV." -ForegroundColor Green
Write-Host "  Scan the QR code on the TV with your phone, then 'Add to Home Screen'."
Write-Host ""
