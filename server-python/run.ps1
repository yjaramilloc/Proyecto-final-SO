param(
    [string]$ServerId = 'app-python-1',
    [int]$Port = 9101,
    [string]$DbHost = '127.0.0.1',
    [int]$DbPort = 3307,
    [string]$DbName = 'bank_db',
    [string]$DbUser = 'bankapp',
    [string]$DbPassword = 'bankapp_pwd',
    [int]$Threads = 32,
    [int]$PoolSize = 10,
    [int]$ArtificialDelayMs = 0
)

$env:SERVER_ID = $ServerId
$env:LISTEN_HOST = '0.0.0.0'
$env:LISTEN_PORT = "$Port"
$env:DB_HOST = $DbHost
$env:DB_PORT = "$DbPort"
$env:DB_NAME = $DbName
$env:DB_USER = $DbUser
$env:DB_PASSWORD = $DbPassword
$env:THREADS = "$Threads"
$env:POOL_SIZE = "$PoolSize"
$env:ARTIFICIAL_DELAY_MS = "$ArtificialDelayMs"

& py "$PSScriptRoot\app_server.py"
