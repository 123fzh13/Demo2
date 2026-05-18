param(
    [int]$Port = 8001,
    [string]$CondaEnvPath = "D:\DeepLearning\Ananconda\envs\demo2"
)

$ErrorActionPreference = "Stop"

$backendRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $CondaEnvPath "python.exe"
$repoRoot = (Resolve-Path (Join-Path $backendRoot "..")).Path
$stdoutLog = Join-Path $repoRoot "server.out.log"
$stderrLog = Join-Path $repoRoot "server.err.log"

if (-not (Test-Path $python)) {
    throw "Python not found: $python"
}

$postgresService = Get-Service -Name "postgresql-x64-18" -ErrorAction SilentlyContinue
if ($postgresService) {
    if ($postgresService.Status -ne "Running") {
        Start-Service -Name "postgresql-x64-18"
    }
} else {
    & (Join-Path $PSScriptRoot "start_local_postgres.ps1") -CondaEnvPath $CondaEnvPath
}

$listener = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.State -eq "Listen" } |
    Select-Object -First 1

if ($listener) {
    throw "Port $Port is already in use by PID $($listener.OwningProcess). Stop it first or use another port."
}

$process = Start-Process `
    -FilePath $python `
    -ArgumentList @("app/main.py") `
    -WorkingDirectory $backendRoot `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -WindowStyle Hidden `
    -PassThru

Write-Output "Backend started on http://127.0.0.1:$Port, PID=$($process.Id)"
