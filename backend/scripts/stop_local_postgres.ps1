param(
    [string]$CondaEnvPath = "D:\DeepLearning\Ananconda\envs\demo2"
)

$ErrorActionPreference = "Stop"

$backendRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$dataDir = Join-Path $backendRoot ".local_pgdata"
$pgCtl = Join-Path $CondaEnvPath "Library\bin\pg_ctl.exe"

if (-not (Test-Path $pgCtl)) {
    throw "pg_ctl not found: $pgCtl"
}

if (-not (Test-Path $dataDir)) {
    Write-Output "PostgreSQL data dir does not exist: $dataDir"
    exit 0
}

& $pgCtl -D $dataDir stop -m fast
