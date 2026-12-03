param(
    [string]$ListenHost = '0.0.0.0',
    [int]$ListenPort = 9000,
    [int]$MetricsPort = 8080,
    [string]$Strategy = 'least_connections',
    [int]$TieSlack = 1,
    [string]$Backends = 'app-java=127.0.0.1:9100,app-python=127.0.0.1:9101'
)

$env:ORCH_LISTEN_HOST = $ListenHost
$env:ORCH_LISTEN_PORT = "$ListenPort"
$env:ORCH_METRICS_PORT = "$MetricsPort"
$env:ORCH_STRATEGY = $Strategy
$env:ORCH_TIE_SLACK = "$TieSlack"
$env:ORCH_BACKENDS = $Backends

& py "$PSScriptRoot\orchestrator.py"
