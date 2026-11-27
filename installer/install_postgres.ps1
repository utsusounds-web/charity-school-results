# Initialize and run the private PostgreSQL cluster used by Charity School Results.
param(
    [Parameter(Mandatory = $true)][string]$AppDir
)
$ErrorActionPreference = "Stop"
$base = Join-Path $env:ProgramData "SchoolResult"
$logDir = Join-Path $base "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
Start-Transcript -Path (Join-Path $logDir "install_postgres.log") -Force
try {
    $config = Get-Content (Join-Path $base "configuration.json") -Raw | ConvertFrom-Json
    $pgBin = Join-Path $AppDir "postgres\bin"
    $pgData = Join-Path $base "data\pgdata"
    $serviceName = "SchoolResultPostgreSQL"  # kept from 1.0 so upgrades reuse the existing cluster
    $dbName = $config.database.name
    $dbUser = $config.database.user
    $dbPort = [int]$config.database.port

    if (-not (Test-Path (Join-Path $pgBin "initdb.exe"))) {
        throw "PostgreSQL binaries are missing from $pgBin"
    }

    if (-not (Test-Path (Join-Path $pgData "PG_VERSION"))) {
        New-Item -ItemType Directory -Force -Path $pgData | Out-Null
        $pwFile = Join-Path $env:TEMP ("schoolresult_pg_" + [guid]::NewGuid().ToString("N") + ".txt")
        Set-Content -Path $pwFile -Value $config.database.password -NoNewline -Encoding ascii
        try {
            & (Join-Path $pgBin "initdb.exe") -D $pgData -U $dbUser --pwfile=$pwFile --auth-host=scram-sha-256 --auth-local=scram-sha-256 -E UTF8 --locale=C | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "initdb failed with exit code $LASTEXITCODE" }
        }
        finally {
            Remove-Item $pwFile -Force -ErrorAction SilentlyContinue
        }
        Add-Content -Path (Join-Path $pgData "postgresql.conf") -Value "`n# Charity School Results settings`nport = $dbPort`nlisten_addresses = '127.0.0.1'`nmax_connections = 120`nshared_buffers = 256MB`npassword_encryption = scram-sha-256"
    }

    $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
    if (-not $service) {
        & (Join-Path $pgBin "pg_ctl.exe") register -N $serviceName -D $pgData -S auto -w
        if ($LASTEXITCODE -ne 0) { throw "Could not register the PostgreSQL service." }
    }
    Start-Service -Name $serviceName
    Write-Host "Waiting for PostgreSQL on port $dbPort (slow disks can take two minutes)..."
    $env:PGPASSWORD = $config.database.password
    $ready = $false
    for ($i = 0; $i -lt 180; $i++) {
        & (Join-Path $pgBin "pg_isready.exe") -h 127.0.0.1 -p $dbPort -U $dbUser | Out-Null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "PostgreSQL did not accept connections on port $dbPort within 180 seconds." }

    $exists = & (Join-Path $pgBin "psql.exe") -h 127.0.0.1 -p $dbPort -U $dbUser -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$dbName'"
    if ($LASTEXITCODE -ne 0) { throw "Could not query the PostgreSQL server." }
    if ($exists.Trim() -ne "1") {
        & (Join-Path $pgBin "createdb.exe") -h 127.0.0.1 -p $dbPort -U $dbUser -E UTF8 $dbName
        if ($LASTEXITCODE -ne 0) { throw "Could not create the $dbName database." }
    }
    $check = & (Join-Path $pgBin "psql.exe") -h 127.0.0.1 -p $dbPort -U $dbUser -d $dbName -tAc "SELECT 1"
    if ($LASTEXITCODE -ne 0 -or $check.Trim() -ne "1") { throw "The $dbName database is not reachable." }
    Write-Host "Charity School Results PostgreSQL is ready on 127.0.0.1:$dbPort."
}
catch {
    Write-Host ("ERROR: " + $_.Exception.Message)
    throw
}
finally {
    Stop-Transcript
}
