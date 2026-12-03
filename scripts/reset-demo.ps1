# Restaura los saldos de demostración.
param([string]$RootPassword = 'bankroot', [int]$Port = 3307)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'db-common.ps1')

$engine = Get-DbEngine -Root $root
$runtime = Join-Path $root '.runtime'
$ini = Join-Path $runtime 'my.ini'

if (-not $engine) { throw 'No se encontró MySQL/MariaDB. Ejecute primero .\scripts\setup-local.ps1' }
if (-not (Test-LocalDbPort -Port $Port)) {
    throw "La base de datos no está escuchando en el puerto $Port. Ejecute .\scripts\start-db.ps1"
}

Invoke-DbSqlFile -Engine $engine -Ini $ini -User 'root' -Password $RootPassword `
    -File (Join-Path $root 'database\reset_demo.sql')
