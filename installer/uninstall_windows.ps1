# Remove Charity School Results services, tasks, firewall rules and (optionally) school data.
param(
    [int]$RemoveData = 0
)
$ErrorActionPreference = "SilentlyContinue"
$base = Join-Path $env:ProgramData "SchoolResult"

& taskkill.exe /IM CharitySchoolResults.exe /F | Out-Null
& taskkill.exe /IM SchoolResult.exe /F | Out-Null
& schtasks.exe /End /TN "SchoolResult Server" | Out-Null
& schtasks.exe /Delete /TN "SchoolResult Server" /F | Out-Null
& schtasks.exe /End /TN "SchoolResult Daily Backup" | Out-Null
& schtasks.exe /Delete /TN "SchoolResult Daily Backup" /F | Out-Null

Stop-Service -Name "SchoolResultPostgreSQL" -Force
Start-Sleep -Seconds 2
& sc.exe delete "SchoolResultPostgreSQL" | Out-Null

Remove-NetFirewallRule -DisplayName "SchoolResult HTTPS" | Out-Null
& certutil.exe -delstore Root "SchoolResult Local Certificate Authority" | Out-Null

if ($RemoveData -eq 1) {
    Remove-Item -Path $base -Recurse -Force
    Write-Host "Charity School Results data was removed."
} else {
    Write-Host "Charity School Results data was kept at $base."
}
