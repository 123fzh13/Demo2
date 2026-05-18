param(
    [int]$Port = 8001
)

$ErrorActionPreference = "Stop"

$listeners = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.State -eq "Listen" }

if (-not $listeners) {
    Write-Output "No backend listener found on port $Port"
    exit 0
}

foreach ($listener in $listeners) {
    Stop-Process -Id $listener.OwningProcess -Force
    Write-Output "Stopped backend PID=$($listener.OwningProcess)"
}
