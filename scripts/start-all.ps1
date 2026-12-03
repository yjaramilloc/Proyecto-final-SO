# Arranca los 3 servicios (app-java, app-python, orquestador) y MariaDB.
param(
    [int]$DelayMs = 0,
    [int]$DbPort = 3307,
    [switch]$SkipDb
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root '.runtime'
$logs = Join-Path $runtime 'logs'
$pids = Join-Path $runtime 'pids'
New-Item -ItemType Directory -Force $logs | Out-Null
New-Item -ItemType Directory -Force $pids | Out-Null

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

function Wait-Port([int]$port, [string]$name, [int]$attempts = 60) {
    for ($i = 0; $i -lt $attempts; $i++) {
        if (Test-Port $port) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "$name no abrió el puerto $port. Revise los logs en $logs"
}

if (-not $SkipDb) {
    & (Join-Path $PSScriptRoot 'start-db.ps1') -Port $DbPort
}

foreach ($port in @(9000, 9100, 9101)) {
    if (Test-Port $port) {
        throw "El puerto $port ya está ocupado. Ejecute .\scripts\stop-all.ps1 y vuelva a intentarlo."
    }
}

& (Join-Path $root 'server-java\build.ps1')
if (-not (Test-Path (Join-Path $root 'client-java\out\BankClient.class'))) {
    & (Join-Path $root 'client-java\build.ps1')
}

$java = (Get-Command java).Source
$python = (& py -c "import sys; print(sys.executable)").Trim()
$javaClasspath = "$root\server-java\out;$root\server-java\lib\mysql-connector-j-9.7.0.jar"

function Start-BankProcess(
    [string]$name,
    [string]$file,
    [string[]]$arguments,
    [hashtable]$environment) {

    foreach ($key in $environment.Keys) {
        Set-Item -Path "env:$key" -Value $environment[$key]
    }
    $quotedArgs = foreach ($argument in $arguments) {
        if ($argument -match '\s') { "`"$argument`"" } else { $argument }
    }
    $process = Start-Process -FilePath $file -ArgumentList ($quotedArgs -join ' ') `
        -WorkingDirectory $root `
        -RedirectStandardOutput (Join-Path $logs "$name.out.log") `
        -RedirectStandardError (Join-Path $logs "$name.err.log") `
        -PassThru -WindowStyle Hidden
    Set-Content -Path (Join-Path $pids "$name.pid") -Value $process.Id
    Write-Host ("  {0,-14} PID {1}" -f $name, $process.Id)
}

Write-Host 'Arrancando servidores de aplicación...'

Start-BankProcess 'app-java' $java @(
    '-Dfile.encoding=UTF-8',
    '-cp', $javaClasspath,
    'AppServer'
) @{
    SERVER_ID = 'app-java-1'
    LISTEN_PORT = '9100'
    DB_HOST = '127.0.0.1'
    DB_PORT = "$DbPort"
    DB_NAME = 'bank_db'
    DB_USER = 'bankapp'
    DB_PASSWORD = 'bankapp_pwd'
    ARTIFICIAL_DELAY_MS = "$DelayMs"
    THREADS = '64'
    POOL_SIZE = '15'
}

Start-BankProcess 'app-python' $python @(
    (Join-Path $root 'server-python\app_server.py')
) @{
    SERVER_ID = 'app-python-1'
    LISTEN_PORT = '9101'
    DB_HOST = '127.0.0.1'
    DB_PORT = "$DbPort"
    DB_NAME = 'bank_db'
    DB_USER = 'bankapp'
    DB_PASSWORD = 'bankapp_pwd'
    ARTIFICIAL_DELAY_MS = "$DelayMs"
    THREADS = '64'
    POOL_SIZE = '15'
}

Start-BankProcess 'orchestrator' $python @(
    (Join-Path $root 'orchestrator-python\orchestrator.py')
) @{
    ORCH_LISTEN_HOST = '0.0.0.0'
    ORCH_LISTEN_PORT = '9000'
    ORCH_METRICS_PORT = '8080'
    ORCH_STRATEGY = 'least_connections'
    ORCH_BACKENDS = 'app-java=127.0.0.1:9100,app-python=127.0.0.1:9101'
    ORCH_HEALTH_INTERVAL = '3'
}

Wait-Port 9100 'app-java'
Wait-Port 9101 'app-python'
Wait-Port 9000 'orquestador'
Start-Sleep -Milliseconds 500

Write-Host ''
Write-Host '=============================================================='
Write-Host ' Sistema levantado'
Write-Host '=============================================================='
Write-Host ' Orquestador:  127.0.0.1:9000'
Write-Host ' app-java:     127.0.0.1:9100'
Write-Host ' app-python:   127.0.0.1:9101'
Write-Host ' Panel:        http://127.0.0.1:8080/'
Write-Host ''
Write-Host ' Cliente:      .\client-java\run.ps1'
Write-Host ' Prueba carga: .\client-java\run-loadtest.ps1 -Count 50'
Write-Host ' Concurrencia: py tools\concurrency_test.py --count 120 --amount 10'
Write-Host ' Detener:      .\scripts\stop-all.ps1'
Write-Host '=============================================================='
