# Creates the local ZoiQuest database cluster on D:, its two databases, and apps/backend/.env.
#
# The cluster is separate from any other PostgreSQL on this computer. It uses an existing
# PostgreSQL 18 installation's programs only, has its own data folder and port, accepts
# connections from this computer only, and runs only when started (scripts/database.ps1).
# Passwords are generated here, written only to .env, and never printed.

param(
  [string]$Bin = "C:\Program Files\PostgreSQL\18\bin",
  [string]$DataDir = "D:\PostgreSQL\zoiquest-data",
  [string]$LogDir = "D:\PostgreSQL\zoiquest-logs",
  [int]$Port = 5434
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

# Refuse anything that could touch another installation or overwrite earlier work.
if (Test-Path $envFile) { throw ".env already exists. Remove it first if you want to recreate the databases." }
if ($DataDir -like "*\Program Files\*") { throw "The data folder must not be inside an existing PostgreSQL installation." }
if ((Test-Path $DataDir) -and (Get-ChildItem $DataDir -Force | Select-Object -First 1)) { throw "$DataDir is not empty." }
if (Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue) { throw "Port $Port is already in use." }
foreach ($tool in "initdb.exe", "pg_ctl.exe", "psql.exe") {
  if (-not (Test-Path (Join-Path $Bin $tool))) { throw "$tool not found in $Bin" }
}

# Temporary files go to D:, not C:.
$tmp = "D:\Temp\zoiquest"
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

# This computer only, its own port, and logs kept inside the data folder on D:.
@"

# ZoiQuest local settings
listen_addresses = '127.0.0.1,::1'
port = $Port
logging_collector = on
log_directory = 'log'
"@ | Add-Content -Path (Join-Path $DataDir "postgresql.conf") -Encoding ascii

& (Join-Path $Bin "pg_ctl.exe") start -D $DataDir -l (Join-Path $LogDir "pg_ctl.log") -w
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
# Local development only. Never commit this file.
ZQ_ENVIRONMENT=development
ZQ_DATABASE_URL=postgresql+psycopg://zoiquest:$appPassword@127.0.0.1:$Port/zoiquest_dev
ZQ_TEST_DATABASE_URL=postgresql+psycopg://zoiquest:$appPassword@127.0.0.1:$Port/zoiquest_test
# Superuser of the local cluster, for maintenance only. The application never uses it.
ZQ_DB_SUPERUSER_URL=postgresql+psycopg://postgres:$superPassword@127.0.0.1:$Port/postgres
"@
[IO.File]::WriteAllText($envFile, $content, $noBom)

Write-Host "Done. The cluster is running on 127.0.0.1:$Port. Stop it with: scripts\database.ps1 stop"
