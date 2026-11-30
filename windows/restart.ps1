<#
  Restarts CouchCast (not the PC). Downloads carry on, and the TV screen
  stays open and reconnects by itself. Used by the phone app's
  Settings > Restart CouchCast.
#>
$Root = Split-Path -Parent $PSScriptRoot
& powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\stop.ps1" -KeepTv -Scoped *> $null
Start-Sleep -Seconds 1
$tvOpen = Get-CimInstance Win32_Process -Filter "Name = 'msedge.exe'" |
    Where-Object { $_.CommandLine -match 'edge-tv' } | Select-Object -First 1
if ($tvOpen) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\start.ps1" -NoTv
} else {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\start.ps1"
}
