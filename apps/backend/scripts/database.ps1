# Starts, stops or reports on the local ZoiQuest database cluster made by setup-database.ps1.
# Usage: scripts\database.ps1 start | stop | status
#
# The cluster is where the command says, else where .env says (setup-database.ps1 writes it there),
# else in the usual folders.

param(
  [Parameter(Mandatory = $true)][ValidateSet("start", "stop", "status")][string]$Action,
  [string]$Bin,
  [string]$DataDir,
  [string]$LogDir
)

$ErrorActionPreference = "Stop"

$places = @{
  BIN = "C:\Program Files\PostgreSQL\18\bin"
  DATA_DIR = "D:\PostgreSQL\zoiquest-data"
  LOG_DIR = "D:\PostgreSQL\zoiquest-logs"
}
$envFile = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.env"))
if (Test-Path -LiteralPath $envFile) {
  foreach ($line in [IO.File]::ReadAllLines($envFile)) {
    if ($line -match "^\s*ZQ_DB_(BIN|DATA_DIR|LOG_DIR)\s*=\s*(\S.*?)\s*$") { $places[$Matches[1]] = $Matches[2] }
  }
}
if (-not $Bin) { $Bin = $places.BIN }
if (-not $DataDir) { $DataDir = $places.DATA_DIR }
if (-not $LogDir) { $LogDir = $places.LOG_DIR }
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
