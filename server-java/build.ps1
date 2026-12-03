# Compila el servidor Java y descarga MySQL Connector/J si hace falta.
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$lib = Join-Path $PSScriptRoot 'lib'
$jar = Join-Path $lib 'mysql-connector-j-9.7.0.jar'
$out = Join-Path $PSScriptRoot 'out'

New-Item -ItemType Directory -Force $lib | Out-Null

if (-not (Test-Path $jar)) {
    Write-Host 'Descargando MySQL Connector/J 9.7.0...'
    $url = 'https://repo1.maven.org/maven2/com/mysql/mysql-connector-j/9.7.0/mysql-connector-j-9.7.0.jar'
    Invoke-WebRequest -Uri $url -OutFile $jar -UseBasicParsing
}

if (Test-Path $out) { Remove-Item -Recurse -Force $out }
New-Item -ItemType Directory -Force $out | Out-Null

$files = @()
$files += (Get-ChildItem (Join-Path $root 'common-java') -Filter '*.java' | ForEach-Object { $_.FullName })
$files += (Get-ChildItem (Join-Path $PSScriptRoot 'src') -Filter '*.java' | ForEach-Object { $_.FullName })

& javac -encoding UTF-8 -d $out -cp $jar $files
if ($LASTEXITCODE -ne 0) { throw "javac falló con código $LASTEXITCODE" }

Write-Host "Compilación OK -> $out"
Write-Host ('Ejecutar: .\run.ps1')
