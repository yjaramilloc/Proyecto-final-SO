# Utilidades compartidas para detectar y operar un MySQL/MariaDB local.
# No requiere instalar nada si ya existe MySQL, MariaDB, Laragon o XAMPP.
# También acepta una copia portátil en .runtime\mysql o .runtime\mariadb.

function Get-DbEngine {
    param([string]$Root)

    $runtime = Join-Path $Root '.runtime'
    $directories = New-Object System.Collections.Generic.List[object]

    $directories.Add([pscustomobject]@{ Kind = 'mysql';   Dir = (Join-Path $runtime 'mysql') })
    $directories.Add([pscustomobject]@{ Kind = 'mariadb'; Dir = (Join-Path $runtime 'mariadb') })

    foreach ($laragonRoot in @('C:\laragon\bin\mysql')) {
        if (Test-Path $laragonRoot) {
            Get-ChildItem -Path $laragonRoot -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending |
                ForEach-Object { $directories.Add([pscustomobject]@{ Kind = 'mysql'; Dir = $_.FullName }) }
        }
    }

    foreach ($programFiles in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
        if (-not $programFiles) { continue }
        foreach ($vendor in @('MySQL', 'MariaDB')) {
            $vendorRoot = Join-Path $programFiles $vendor
            if (Test-Path $vendorRoot) {
                Get-ChildItem -Path $vendorRoot -Directory -ErrorAction SilentlyContinue |
                    Sort-Object Name -Descending |
                    ForEach-Object {
                        $kind = if ($vendor -eq 'MariaDB') { 'mariadb' } else { 'mysql' }
                        $directories.Add([pscustomobject]@{ Kind = $kind; Dir = $_.FullName })
                    }
            }
        }
    }

    $directories.Add([pscustomobject]@{ Kind = 'mysql';   Dir = 'C:\xampp\mysql' })
    $directories.Add([pscustomobject]@{ Kind = 'mariadb'; Dir = 'C:\xampp\mysql' })

    $envBin = $null
    if ($env:MYSQL_HOME) { $directories.Add([pscustomobject]@{ Kind = 'mysql'; Dir = $env:MYSQL_HOME }) }

    foreach ($candidate in $directories) {
        if (-not (Test-Path $candidate.Dir)) { continue }

        $possibleBins = @((Join-Path $candidate.Dir 'bin'))
        Get-ChildItem -Path $candidate.Dir -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { $possibleBins += (Join-Path $_.FullName 'bin') }

        foreach ($bin in $possibleBins) {
            $isMaria = $candidate.Kind -eq 'mariadb'
            $serverName = if ($isMaria) { 'mariadbd.exe' } else { 'mysqld.exe' }
            $clientName = if ($isMaria) { 'mariadb.exe' } else { 'mysql.exe' }
            $adminName = if ($isMaria) { 'mariadb-admin.exe' } else { 'mysqladmin.exe' }

            if (Test-Path (Join-Path $bin $serverName)) {
                $baseDir = Split-Path -Parent $bin
                $isMariaActual = Test-Path (Join-Path $bin 'mariadbd.exe')
                if ($isMariaActual) {
                    $serverName = 'mariadbd.exe'
                    $clientName = 'mariadb.exe'
                    $adminName = 'mariadb-admin.exe'
                } else {
                    $serverName = 'mysqld.exe'
                    $clientName = 'mysql.exe'
                    $adminName = 'mysqladmin.exe'
                }

                return [pscustomobject]@{
                    Kind   = if ($isMariaActual) { 'mariadb' } else { 'mysql' }
                    Bin    = $bin
                    Base   = $baseDir
                    Server = (Join-Path $bin $serverName)
                    Client = (Join-Path $bin $clientName)
                    Admin  = (Join-Path $bin $adminName)
                }
            }
        }
    }

    return $null
}

function Test-LocalDbPort {
    param([int]$Port, [string]$HostName = '127.0.0.1')
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect($HostName, $Port)
        $client.Close()
        return $true
    } catch {
        return $false
    }
}

function Wait-LocalDbPort {
    param([int]$Port, [int]$Attempts = 120)
    for ($i = 0; $i -lt $Attempts; $i++) {
        if (Test-LocalDbPort -Port $Port) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Start-LocalDbProcess {
    param(
        [pscustomobject]$Engine,
        [string]$Ini,
        [int]$Port,
        [string]$LogDir,
        [string]$PidDir
    )

    if (Test-LocalDbPort -Port $Port) {
        Write-Host "La base de datos ya está escuchando en el puerto $Port."
        return $null
    }

    New-Item -ItemType Directory -Force $LogDir | Out-Null
    New-Item -ItemType Directory -Force $PidDir | Out-Null

    $process = Start-Process -FilePath $Engine.Server `
        -ArgumentList "--defaults-file=`"$Ini`"", '--console' `
        -RedirectStandardOutput (Join-Path $LogDir 'db.out.log') `
        -RedirectStandardError (Join-Path $LogDir 'db.err.log') `
        -PassThru -WindowStyle Hidden
    Set-Content -Path (Join-Path $PidDir 'db.pid') -Value $process.Id

    if (-not (Wait-LocalDbPort -Port $Port)) {
        throw "La base de datos no arrancó en el puerto $Port. Revise $(Join-Path $LogDir 'db-error.log')"
    }
    Write-Host "Base de datos iniciada en 127.0.0.1:$Port ($($Engine.Kind))."
    return $process
}

function Invoke-DbSql {
    param(
        [pscustomobject]$Engine,
        [string]$Ini,
        [string]$User = 'root',
        [string]$Password = '',
        [string]$Sql,
        [switch]$SkipPassword
    )

    $arguments = @("--defaults-file=$Ini", "--user=$User")
    if ($SkipPassword) {
        $arguments += '--skip-password'
    } elseif ($Password -ne '') {
        $arguments += "--password=$Password"
    }
    $arguments += "--execute=$Sql"

    & $Engine.Client @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Error ejecutando SQL (código $LASTEXITCODE)."
    }
}

function Invoke-DbSqlFile {
    param(
        [pscustomobject]$Engine,
        [string]$Ini,
        [string]$User = 'root',
        [string]$Password = '',
        [string]$File
    )

    $sql = Get-Content -Raw -Encoding UTF8 $File
    Invoke-DbSql -Engine $Engine -Ini $Ini -User $User -Password $Password -Sql $sql
}

function Stop-LocalDbProcess {
    param(
        [pscustomobject]$Engine,
        [string]$Ini,
        [string]$PidFile,
        [string]$RootPassword = 'bankroot'
    )

    if (Test-Path $Engine.Admin) {
        & $Engine.Admin "--defaults-file=$Ini" '--user=root' "--password=$RootPassword" shutdown 2>$null
        Start-Sleep -Milliseconds 800
    }

    if (Test-Path $PidFile) {
        $processId = Get-Content $PidFile
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
}
