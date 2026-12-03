# Detiene la base de datos local de forma ordenada.
param([string]$RootPassword = 'bankroot')

$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'db-common.ps1')

$engine = Get-DbEngine -Root $root
$runtime = Join-Path $root '.runtime'
$ini = Join-Path $runtime 'my.ini'
$pidFile = Join-Path $runtime 'pids\db.pid'

if ($engine -and (Test-Path $ini)) {
    Stop-LocalDbProcess -Engine $engine -Ini $ini -PidFile $pidFile -RootPassword $RootPassword
}
Write-Host 'Base de datos detenida.'
