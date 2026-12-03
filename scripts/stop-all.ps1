# Detiene todos los servicios y la base de datos.
param([switch]$KeepDb, [string]$RootPassword = 'bankroot')

$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
$pids = Join-Path $root '.runtime\pids'

# Matar por PID registrado.
foreach ($name in @('orchestrator', 'app-python', 'app-java')) {
    $pidFile = Join-Path $pids "$name.pid"
    if (Test-Path $pidFile) {
        $processId = Get-Content $pidFile
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        Remove-Item $pidFile -Force
        Write-Host "Detenido $name (PID $processId)"
    }
}

# Limpiar procesos huérfanos que aún escuchen en los puertos del proyecto.
foreach ($port in @(9000, 9100, 9101, 8080)) {
    Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique |
        ForEach-Object {
            Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
            Write-Host "Liberado el puerto $port (PID $_)"
        }
}

if (-not $KeepDb) {
    & (Join-Path $PSScriptRoot 'stop-db.ps1') -RootPassword $RootPassword
}
