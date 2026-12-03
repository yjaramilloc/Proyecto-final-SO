# Compila el cliente Java (sin dependencias externas).
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $PSScriptRoot 'out'

if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $out | Out-Null

$files = @()
$files += (Get-ChildItem (Join-Path $root 'common-java') -Filter '*.java' | ForEach-Object { $_.FullName })
$files += (Get-ChildItem (Join-Path $PSScriptRoot 'src') -Filter '*.java' | ForEach-Object { $_.FullName })

& javac -encoding UTF-8 -d $out $files
if ($LASTEXITCODE -ne 0) { throw "javac falló con código $LASTEXITCODE" }

Write-Host "Cliente compilado -> $out"
Write-Host "Ejecutar: .\run.ps1 [host] [puerto]"
Write-Host "Carga:    .\run-loadtest.ps1 -Count 50"
