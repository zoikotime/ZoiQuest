# Starts, stops or reports on the local ZoiQuest database cluster made by setup-database.ps1.
# Usage: scripts\database.ps1 start | stop | status

param(
  [Parameter(Mandatory = $true)][ValidateSet("start", "stop", "status")][string]$Action,
  [string]$Bin = "C:\Program Files\PostgreSQL\18\bin",
  [string]$DataDir = "D:\PostgreSQL\zoiquest-data",
  [string]$LogDir = "D:\PostgreSQL\zoiquest-logs"
)

$ErrorActionPreference = "Stop"
$pgCtl = Join-Path $Bin "pg_ctl.exe"

switch ($Action) {
  "start" {
    # Started as its own process so the server never holds this console's output open.
    $p = Start-Process -FilePath $pgCtl -WindowStyle Hidden -PassThru `
      -ArgumentList "start", "-D", "`"$DataDir`"", "-l", "`"$(Join-Path $LogDir 'pg_ctl.log')`"", "-w"
    $p.WaitForExit()
    & $pgCtl status -D $DataDir
  }
  "stop" { & $pgCtl stop -D $DataDir -m fast -w }
  "status" { & $pgCtl status -D $DataDir }
}
exit $LASTEXITCODE
