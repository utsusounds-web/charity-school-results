# Firewall rule, auto-start and daily backup tasks, local CA trust and name resolution.
param(
    [Parameter(Mandatory = $true)][string]$AppDir,
    [int]$HttpsPort = 443
)
$ErrorActionPreference = "Stop"
$base = Join-Path $env:ProgramData "SchoolResult"
$exe = Join-Path $AppDir "CHERITHSCHOOLS.exe"
$logDir = Join-Path $base "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
Start-Transcript -Path (Join-Path $logDir "configure_windows.log") -Force
try {
    # The rule and scheduled-task names keep their 1.0 names so an upgrade
    # replaces them in place instead of leaving duplicates behind.
    Remove-NetFirewallRule -DisplayName "SchoolResult HTTPS" -ErrorAction SilentlyContinue
    New-NetFirewallRule -DisplayName "SchoolResult HTTPS" -Direction Inbound -Action Allow -Protocol TCP -LocalPort $HttpsPort -Profile Private,Domain -Description "CHERITH SCHOOLS teacher portal" | Out-Null
    if (-not (Get-NetFirewallRule -DisplayName "SchoolResult HTTPS" -ErrorAction SilentlyContinue)) {
        throw "Could not create the CHERITH SCHOOLS firewall rule."
    }

    # Use the ScheduledTasks cmdlets rather than schtasks.exe: passing the
    # quoted executable path through schtasks from PowerShell 5.1 is
    # unreliable and failed with "unspecified error" on a real machine.
    $principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" -LogonType Interactive -RunLevel Highest
    $serverAction = New-ScheduledTaskAction -Execute $exe -Argument "--server"
    $serverTrigger = New-ScheduledTaskTrigger -AtLogOn
    Register-ScheduledTask -TaskName "SchoolResult Server" -Action $serverAction -Trigger $serverTrigger -Principal $principal -Force | Out-Null
    $backupAction = New-ScheduledTaskAction -Execute $exe -Argument "--backup"
    $backupTrigger = New-ScheduledTaskTrigger -Daily -At "20:00"
    Register-ScheduledTask -TaskName "SchoolResult Daily Backup" -Action $backupAction -Trigger $backupTrigger -Principal $principal -Force | Out-Null

    $ca = Join-Path $base "certs\schoolresult-ca.crt"
    if (Test-Path $ca) {
        & certutil.exe -addstore -f Root $ca | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Could not trust the school certificate (certutil exit $LASTEXITCODE)." }
    } else {
        throw "The school certificate is missing from $ca."
    }

    # Make the friendly name resolve on the server computer itself. Phones still
    # need local name resolution or the numeric IP address shown by the panel.
    $hosts = Join-Path $env:SystemRoot "System32\drivers\etc\hosts"
    if (-not (Select-String -Path $hosts -Pattern "schoolresult\.local" -Quiet)) {
        Add-Content -Path $hosts -Value "`r`n127.0.0.1 schoolresult.local # CHERITH SCHOOLS"
    }

    Start-ScheduledTask -TaskName "SchoolResult Server"
    Write-Host "Windows firewall, certificate trust, auto-start and daily backup are configured."
}
catch {
    Write-Host ("ERROR: " + $_.Exception.Message)
    throw
}
finally {
    Stop-Transcript
}
