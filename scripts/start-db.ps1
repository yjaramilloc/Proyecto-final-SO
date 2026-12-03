# Inicia la base de datos local si no está corriendo.
param([int]$Port = 3307)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'db-common.ps1')

$engine = Get-DbEngine -Root $root
$runtime = Join-Path $root '.runtime'
$ini = Join-Path $runtime 'my.ini'
$logs = Join-Path $runtime 'logs'
$pids = Join-Path $runtime 'pids'

if (-not $engine) {
    throw 'No se encontró MySQL/MariaDB. Ejecute primero .\scripts\setup-local.ps1'
}
if (-not (Test-Path $ini)) {
    throw 'La base de datos local no está inicializada. Ejecute primero .\scripts\setup-local.ps1'
}

Start-LocalDbProcess -Engine $engine -Ini $ini -Port $Port -LogDir $logs -PidDir $pids | Out-Null
