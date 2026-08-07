<#
.SYNOPSIS
    Removes the Alocity Link Windows Service.

.DESCRIPTION
    Stops and deregisters the service. Configuration, state and logs are left exactly
    where they are, so reinstalling later resumes rather than starts over.

    Run from an elevated PowerShell:

        .\uninstall_service.ps1
#>

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$ServiceName = 'AlocityLink'

$identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'This script must be run from an elevated PowerShell (Run as administrator).'
}

$service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if (-not $service) {
    Write-Host "  $ServiceName is not installed. Nothing to do."
    return
}

if ($service.Status -ne 'Stopped') {
    Write-Host '  Stopping…'
    Stop-Service -Name $ServiceName -Force
    $service.WaitForStatus('Stopped', '00:00:30')
}

& sc.exe delete $ServiceName | Out-Null
if ($LASTEXITCODE -ne 0) { throw "sc.exe delete failed with exit code $LASTEXITCODE." }

Write-Host ''
Write-Host "  $ServiceName has been removed."
Write-Host '  config.json, state\state.json and logs\ were left in place.'
Write-Host ''
