# Prepara todo el entorno local: base de datos MySQL/MariaDB, esquema, Java y Python.
# Detecta automáticamente MySQL, MariaDB, Laragon o XAMPP instalados.
param(
    [int]$Port = 3307,
    [string]$RootPassword = 'bankroot',
    [switch]$ForceInit,
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'db-common.ps1')

$runtime = Join-Path $root '.runtime'
$data = Join-Path $runtime 'data'
$logs = Join-Path $runtime 'logs'
$pids = Join-Path $runtime 'pids'
$ini = Join-Path $runtime 'my.ini'

foreach ($dir in @($runtime, $logs, $pids)) {
    New-Item -ItemType Directory -Force $dir | Out-Null
}

$engine = Get-DbEngine -Root $root
if (-not $engine) {
    throw @'
No se encontró un servidor MySQL ni MariaDB.

Opciones:
  1. Instale MySQL 8.x o MariaDB 10.6+ y vuelva a ejecutar este script.
  2. Si ya lo tiene instalado en otra ruta, copie su carpeta a .runtime\mysql
     (debe quedar .runtime\mysql\bin\mysqld.exe).
  3. Si usa Laragon, XAMPP o una instalación estándar, el script lo detecta solo.

Descargas oficiales:
  MySQL:   https://dev.mysql.com/downloads/mysql/
  MariaDB: https://mariadb.org/download/
'@
}

Write-Host "Motor detectado: $($engine.Kind) en $($engine.Base)"

if ($ForceInit -and (Test-Path $data)) {
    Write-Host 'Eliminando datos anteriores (-ForceInit)...'
    Remove-Item -Recurse -Force $data
}

$logError = (Join-Path $logs 'db-error.log') -replace '\\', '/'
$basedir = $engine.Base -replace '\\', '/'
$datadir = $data -replace '\\', '/'

$mysqlx = ''
if ($engine.Kind -eq 'mysql') {
    $mysqlx = "`nmysqlx=0"
}

$iniContent = @"
[client]
host=127.0.0.1
port=$Port
default-character-set=utf8mb4

[mysqld]
basedir=$basedir
datadir=$datadir
port=$Port
bind-address=127.0.0.1
character-set-server=utf8mb4
collation-server=utf8mb4_unicode_ci
max_connections=300
log_error=$logError$mysqlx
"@
Set-Content -Path $ini -Value $iniContent -Encoding ASCII

$needsInit = -not (Test-Path (Join-Path $data 'mysql'))
if ($needsInit) {
    New-Item -ItemType Directory -Force $data | Out-Null
    Write-Host "Inicializando la base de datos en $data ..."

    if ($engine.Kind -eq 'mysql') {
        $initLog = Join-Path $logs 'db-init.log'
        & $engine.Server '--no-defaults' '--initialize-insecure' `
            "--basedir=$($engine.Base)" "--datadir=$data" "--log-error=$initLog"
        if ($LASTEXITCODE -ne 0) {
            throw "La inicialización de MySQL falló (código $LASTEXITCODE). Revise $initLog"
        }
    } else {
        $installDb = Join-Path $engine.Bin 'mariadb-install-db.exe'
        if (-not (Test-Path $installDb)) { throw "No se encontró $installDb" }
        & $installDb "--basedir=$($engine.Base)" "--datadir=$data" "--password=$RootPassword"
        if ($LASTEXITCODE -ne 0) {
            throw "mariadb-install-db falló con código $LASTEXITCODE"
        }
    }
}

Start-LocalDbProcess -Engine $engine -Ini $ini -Port $Port -LogDir $logs -PidDir $pids | Out-Null

if ($needsInit -and $engine.Kind -eq 'mysql') {
    Write-Host 'Configurando la contraseña de root...'
    $rootSql = @"
ALTER USER 'root'@'localhost' IDENTIFIED BY '$RootPassword';
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '$RootPassword';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;
FLUSH PRIVILEGES;
"@
    Invoke-DbSql -Engine $engine -Ini $ini -User 'root' -Sql $rootSql -SkipPassword
}

Write-Host 'Creando esquema, datos de prueba y usuario de aplicación...'
Invoke-DbSqlFile -Engine $engine -Ini $ini -User 'root' -Password $RootPassword `
    -File (Join-Path $root 'database\schema.sql')
Invoke-DbSqlFile -Engine $engine -Ini $ini -User 'root' -Password $RootPassword `
    -File (Join-Path $root 'database\seed.sql')
Invoke-DbSqlFile -Engine $engine -Ini $ini -User 'root' -Password $RootPassword `
    -File (Join-Path $root 'database\user_local.sql')

if (-not $SkipBuild) {
    Write-Host 'Compilando servidor y cliente Java...'
    & (Join-Path $root 'server-java\build.ps1')
    & (Join-Path $root 'client-java\build.ps1')

    Write-Host 'Instalando dependencias Python (PyMySQL)...'
    & py -m pip install --disable-pip-version-check -q -r (Join-Path $root 'server-python\requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias Python' }
}

Write-Host ''
Write-Host '=============================================================='
Write-Host ' Entorno local listo'
Write-Host '=============================================================='
Write-Host " Base de datos: 127.0.0.1:$Port  ($($engine.Kind), root / $RootPassword)"
Write-Host ' Usuario app:   bankapp / bankapp_pwd   Base: bank_db'
Write-Host ' Cuentas:       1001/1234, 1002/1234, 1003/1234, 1004/5678'
Write-Host ''
Write-Host ' Siguiente paso:  .\scripts\start-all.ps1'
Write-Host ' Panel:           http://127.0.0.1:8080/'
Write-Host ' Cliente:         .\client-java\run.ps1'
Write-Host '=============================================================='
