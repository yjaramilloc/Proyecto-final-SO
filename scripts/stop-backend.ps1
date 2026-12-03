# Detiene un solo servidor de aplicación (útil para probar failover).
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('app-java', 'app-python')]
    [string]$Name
)

$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
$pids = Join-Path $root '.runtime\pids'
$pidFile = Join-Path $pids "$Name.pid"
$port = if ($Name -eq 'app-java') { 9100 } else { 9101 }

if (Test-Path $pidFile) {
    $processId = Get-Content $pidFile
    Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    Remove-Item $pidFile -Force
    Write-Host "Detenido $Name (PID $processId)"
} else {
    Write-Host "No hay PID registrado para $Name."
}

Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object {
        Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
        Write-Host "Liberado el puerto $port (PID $_)"
    }
