param(
    [int]$Port = 5432,
    [string]$Database = "aicontent",
    [string]$User = "postgres",
    [string]$CondaEnvPath = "D:\DeepLearning\Ananconda\envs\demo2"
)

$ErrorActionPreference = "Stop"

$backendRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$dataDir = Join-Path $backendRoot ".local_pgdata"
$logFile = Join-Path $backendRoot ".local_pgdata.log"
$pgBin = Join-Path $CondaEnvPath "Library\bin"

$initdb = Join-Path $pgBin "initdb.exe"
$pgCtl = Join-Path $pgBin "pg_ctl.exe"
$createdb = Join-Path $pgBin "createdb.exe"
$psql = Join-Path $pgBin "psql.exe"

foreach ($tool in @($initdb, $pgCtl, $createdb, $psql)) {
    if (-not (Test-Path $tool)) {
        throw "PostgreSQL tool not found: $tool. Install it with: conda install -n demo2 -c conda-forge postgresql"
    }
}

if (-not (Test-Path $dataDir)) {
    & $initdb -D $dataDir -U $User -A trust -E UTF8 --locale=C
}

$listener = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.State -eq "Listen" -and $_.LocalAddress -in @("127.0.0.1", "0.0.0.0", "::") } |
    Select-Object -First 1

if (-not $listener) {
    & $pgCtl -D $dataDir -l $logFile -o "-p $Port -h 127.0.0.1" start
}

$exists = & $psql -h 127.0.0.1 -p $Port -U $User -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$Database'"
if ($exists.Trim() -ne "1") {
    & $createdb -h 127.0.0.1 -p $Port -U $User $Database
}

Write-Output "PostgreSQL is ready on 127.0.0.1:$Port, database=$Database, data=$dataDir"
