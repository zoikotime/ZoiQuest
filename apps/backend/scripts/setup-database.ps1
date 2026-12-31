# Creates the local ZoiQuest database cluster, its two databases, and apps/backend/.env with every
# setting the programs need on this computer.
#
# The cluster is separate from any other PostgreSQL on this computer. It uses an existing
# PostgreSQL 18 installation's programs only, has its own data folder and port, accepts
# connections from this computer only, and runs only when started (scripts/database.ps1).
# Passwords are generated here, written only to .env, and never printed.
#
# The folders are on D: unless others are given. A second copy of the project on the same computer
# needs folders and ports of its own.

[CmdletBinding()]
param(
  [string]$Bin = "C:\Program Files\PostgreSQL\18\bin",
  [string]$DataDir = "D:\PostgreSQL\zoiquest-data",
  [string]$LogDir = "D:\PostgreSQL\zoiquest-logs",
  [string]$LocalDir = "D:\ZoiQuestLocal",  # stored pages, the programs' logs and temporary files
  [int]$Port = 5434,
  [int]$ApiPort = 8000,
  [int]$ConsolePort = 3000
)

$ErrorActionPreference = "Stop"
$envFile = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.env"))
$noBom = New-Object Text.UTF8Encoding($false)

function New-Secret {
  # 32 random letters and digits, so no quoting is needed anywhere.
  $chars = [char[]]"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
  $bytes = New-Object byte[] 32
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

foreach ($folder in $DataDir, $LogDir, $LocalDir) {
  if ($folder -match "^([A-Za-z]):" -and -not (Test-Path "$($Matches[1]):\")) {
    throw ("There is no drive $($Matches[1]): on this computer. Name folders on another one, for example: " +
      "scripts\setup-database.ps1 -DataDir C:\ZoiQuest\database -LogDir C:\ZoiQuest\database-logs -LocalDir C:\ZoiQuest\files")
  }
}
$DataDir, $LogDir, $LocalDir = $DataDir, $LogDir, $LocalDir | ForEach-Object {
  $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($_)
}

# Refuse anything that could touch another installation or overwrite earlier work.
if (Test-Path $envFile) { throw ".env already exists. Remove it first if you want to recreate the databases." }
if ($DataDir -like "*\Program Files\*") { throw "The data folder must not be inside an existing PostgreSQL installation." }
if ((Test-Path $DataDir) -and (Get-ChildItem $DataDir -Force | Select-Object -First 1)) { throw "$DataDir is not empty." }
if (Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue) { throw "Port $Port is already in use." }
foreach ($tool in "initdb.exe", "pg_ctl.exe", "psql.exe") {
  if (-not (Test-Path (Join-Path $Bin $tool))) { throw "$tool not found in $Bin" }
}

# Temporary files go to the project's own folder too, not to C:.
$tmp = Join-Path $LocalDir "temp"
New-Item -ItemType Directory -Force $tmp, $LogDir | Out-Null
$env:TEMP = $tmp; $env:TMP = $tmp

$superPassword = New-Secret
$appPassword = New-Secret
$pwFile = Join-Path $tmp ("pw-" + [guid]::NewGuid() + ".txt")

try {
  [IO.File]::WriteAllText($pwFile, $superPassword, [Text.Encoding]::ASCII)
  & (Join-Path $Bin "initdb.exe") -D $DataDir -U postgres --pwfile=$pwFile -A scram-sha-256 `
    -E UTF8 --locale=C --locale-provider=builtin --builtin-locale=C.UTF-8 --data-checksums
  if ($LASTEXITCODE -ne 0) { throw "initdb failed" }
} finally {
  if (Test-Path $pwFile) { Remove-Item $pwFile -Force }
}

# This computer only, its own port, and logs kept inside the data folder.
@"

# ZoiQuest local settings
listen_addresses = '127.0.0.1,::1'
port = $Port
logging_collector = on
log_directory = 'log'
"@ | Add-Content -Path (Join-Path $DataDir "postgresql.conf") -Encoding ascii

& (Join-Path $PSScriptRoot "database.ps1") start -Bin $Bin -DataDir $DataDir -LogDir $LogDir
if ($LASTEXITCODE -ne 0) { throw "The cluster did not start. See $LogDir\pg_ctl.log" }

$env:PGPASSWORD = $superPassword
try {
  @"
CREATE ROLE zoiquest LOGIN PASSWORD '$appPassword';
CREATE DATABASE zoiquest_dev OWNER zoiquest;
CREATE DATABASE zoiquest_test OWNER zoiquest;
REVOKE ALL ON DATABASE zoiquest_dev, zoiquest_test FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE zoiquest_dev, zoiquest_test TO zoiquest;
"@ | & (Join-Path $Bin "psql.exe") -h 127.0.0.1 -p $Port -U postgres -d postgres -v ON_ERROR_STOP=1 -q
  if ($LASTEXITCODE -ne 0) { throw "Creating the role and databases failed" }
} finally {
  Remove-Item Env:PGPASSWORD
}

$content = @"
# Local development only. Never commit this file. .env.example explains the settings and lists more.
ZQ_ENVIRONMENT=development
ZQ_DATABASE_URL=postgresql+psycopg://zoiquest:$appPassword@127.0.0.1:$Port/zoiquest_dev
ZQ_TEST_DATABASE_URL=postgresql+psycopg://zoiquest:$appPassword@127.0.0.1:$Port/zoiquest_test
# Superuser of the local cluster, for maintenance only. The application never uses it.
ZQ_DB_SUPERUSER_URL=postgresql+psycopg://postgres:$superPassword@127.0.0.1:$Port/postgres
# Where the cluster is, for scripts\database.ps1.
ZQ_DB_BIN=$Bin
ZQ_DB_DATA_DIR=$DataDir
ZQ_DB_LOG_DIR=$LogDir

# Stored pages, the programs' logs and temporary files.
ZQ_LOCAL_DIRECTORY=$LocalDir
ZQ_CONTENT_ROOT=$(Join-Path $LocalDir "content")

# What scripts\services.ps1 starts. There is no sign-in yet: the console works as this test identity.
ZQ_API_PORT=$ApiPort
ZQ_CONSOLE_PORT=$ConsolePort
ZQ_DEV_IDENTITY=admin@zoiquest.test
"@
# With a line break at the end, so a setting added later starts on a line of its own.
[IO.File]::WriteAllText($envFile, "$content`n", $noBom)

Write-Host "Done. The cluster is running on 127.0.0.1:$Port. Stop it with: scripts\database.ps1 stop"
