# Starts, stops or reports on ZoiQuest on this computer: the database, the API, both workers and the
# console. app\services.py does the work and explains it.
# Usage: scripts\services.ps1 start | stop | status  [api] [website-worker] [search-worker] [console]

param(
  [Parameter(Mandatory = $true, Position = 0)][ValidateSet("start", "stop", "status")][string]$Action,
  [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Names = @()
)

Push-Location (Join-Path $PSScriptRoot "..")
try {
  & ".venv\Scripts\python.exe" -m app.services $Action @Names
  exit $LASTEXITCODE
} finally { Pop-Location }
