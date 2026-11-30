<#
  Goes back to the version of CouchCast that was installed before the last
  update. Your settings, library and downloads stay as they are.

      powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\CouchCast\app\windows\rollback.ps1"
#>
& powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\update.ps1" -Rollback -Dest (Split-Path -Parent $PSScriptRoot)
exit $LASTEXITCODE
