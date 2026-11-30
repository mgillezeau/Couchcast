<#
  Stops CouchCast, its player and the TV screen. CouchCast's qBittorrent keeps
  running so downloads carry on.
     -KeepTv   leave the TV screen open (used while updating)
     -Scoped   stop only the copy in this folder, found by its port, and
               nothing else called couchcast (used while updating and testing)
#>
param([switch]$KeepTv, [switch]$Scoped)
$Root = Split-Path -Parent $PSScriptRoot

$port = 8765
if (Test-Path "$Root\config.toml") {
    $m = Select-String -Path "$Root\config.toml" -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
    if ($m) { $port = [int]$m.Matches[0].Groups[1].Value }
}
$isServer = { param($p) $p -and $p.Name -match '^pythonw?\.exe$' -and $p.CommandLine -match '-m couchcast' }

# The copy listening on this install's port, and the launcher that started it.
$servers = @()
$listening = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique
foreach ($id in $listening) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId = $id"
    if (& $isServer $p) {
        $servers += $p
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($p.ParentProcessId)"
        if (& $isServer $parent) { $servers += $parent }
    }
}
if (-not $Scoped) {
    # Also any copy that never got as far as listening.
    $servers += Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
        Where-Object { $_.CommandLine -match '-m couchcast' }
}
$ids = $servers | Select-Object -ExpandProperty ProcessId -Unique
foreach ($id in $ids) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }

# Each server names its player's pipe after its own process id.
Get-CimInstance Win32_Process -Filter "Name = 'mpv.exe'" | Where-Object {
    $cmd = $_.CommandLine
    if ($Scoped) { $ids | Where-Object { $cmd -match "couchcast-mpv-$_\b" } } else { $cmd -match 'couchcast-mpv' }
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

if (-not $KeepTv) {
    Get-CimInstance Win32_Process -Filter "Name = 'msedge.exe'" |
        Where-Object { $_.CommandLine -match 'edge-tv' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
Write-Host "CouchCast stopped."
