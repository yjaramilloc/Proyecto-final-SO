# Muestra el estado de puertos y métricas del orquestador.
$ErrorActionPreference = 'SilentlyContinue'

function Test-Port([int]$port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect('127.0.0.1', $port)
        $client.Close()
        return $true
    } catch {
        return $false
    }
}

$services = @(
    @{ Name = 'Base de datos'; Port = 3307 },
    @{ Name = 'Orquestador'; Port = 9000 },
    @{ Name = 'app-java'; Port = 9100 },
    @{ Name = 'app-python'; Port = 9101 },
    @{ Name = 'Panel'; Port = 8080 }
)

Write-Host '================ ESTADO ================'
foreach ($service in $services) {
    $status = if (Test-Port $service.Port) { 'OK' } else { 'CAIDO' }
    Write-Host (" {0,-14} puerto {1,-5} {2}" -f $service.Name, $service.Port, $status)
}
Write-Host '========================================'

try {
    Write-Host ''
    Write-Host 'Métricas del orquestador:'
    Invoke-RestMethod -Uri 'http://127.0.0.1:8080/metrics' -TimeoutSec 3 |
        ConvertTo-Json -Depth 6
} catch {
    Write-Host 'No se pudo consultar el panel de métricas.'
}
