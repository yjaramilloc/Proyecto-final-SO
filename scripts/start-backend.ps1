# Arranca un solo servidor de aplicación (útil para probar failover).
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('app-java', 'app-python')]
    [string]$Name,
    [int]$DbPort = 3307,
    [int]$DelayMs = 0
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

$port = if ($Name -eq 'app-java') { 9100 } else { 9101 }
if (Test-Port $port) { throw "El puerto $port ya está ocupado. Detenga $Name primero." }

$common = @{
    SERVER_ID           = if ($Name -eq 'app-java') { 'app-java-1' } else { 'app-python-1' }
    LISTEN_PORT         = "$port"
    DB_HOST             = '127.0.0.1'
    DB_PORT             = "$DbPort"
    DB_NAME             = 'bank_db'
    DB_USER             = 'bankapp'
    DB_PASSWORD         = 'bankapp_pwd'
    ARTIFICIAL_DELAY_MS = "$DelayMs"
    THREADS             = '64'
    POOL_SIZE           = '15'
}
foreach ($key in $common.Keys) { Set-Item -Path "env:$key" -Value $common[$key] }

if ($Name -eq 'app-java') {
    & (Join-Path $root 'server-java\build.ps1') | Out-Host
    $java = (Get-Command java).Source
    $classpath = "$root\server-java\out;$root\server-java\lib\mysql-connector-j-9.7.0.jar"
    $file = $java
    $arguments = @('-Dfile.encoding=UTF-8', '-cp', "`"$classpath`"", 'AppServer')
} else {
    $file = (& py -c "import sys; print(sys.executable)").Trim()
    $script = Join-Path $root 'server-python\app_server.py'
    $arguments = @("`"$script`"")
}

$process = Start-Process -FilePath $file -ArgumentList ($arguments -join ' ') `
    -WorkingDirectory $root `
    -RedirectStandardOutput (Join-Path $logs "$Name.out.log") `
    -RedirectStandardError (Join-Path $logs "$Name.err.log") `
    -PassThru -WindowStyle Hidden
Set-Content -Path (Join-Path $pids "$Name.pid") -Value $process.Id

for ($i = 0; $i -lt 60; $i++) {
    if (Test-Port $port) {
        Write-Host "$Name iniciado en 127.0.0.1:$port (PID $($process.Id))"
        return
    }
    Start-Sleep -Milliseconds 500
}
throw "$Name no abrió el puerto $port. Revise los logs en $logs"
