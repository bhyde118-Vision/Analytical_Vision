<#
.SYNOPSIS
    Installs Alocity Link as a Windows Service.

.DESCRIPTION
    Registers the service, sets it to start automatically at boot, gives it a restart
    policy (three restarts, sixty seconds apart), pins the installation folder into the
    service entry so relative paths in config.json resolve correctly, and starts it.

    Run from an elevated PowerShell:

        .\install_service.ps1

.PARAMETER InstallRoot
    The installation folder. Defaults to the folder two levels above this script.

.PARAMETER NoStart
    Register the service but leave it stopped.
#>

[CmdletBinding()]
param(
    [string]$InstallRoot,
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'

$ServiceName    = 'AlocityLink'
$DisplayName    = 'Alocity Link Sync Service'
$Description    = 'Synchronises the vendor resident export with the Alocity access-control platform: creates users, assigns access groups, sends selfie invitations and issues mobile credentials.'

function Assert-Administrator {
    $identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'This script must be run from an elevated PowerShell (Run as administrator).'
    }
}

function Resolve-InstallRoot {
    if ($InstallRoot) { return (Resolve-Path $InstallRoot).Path }
    return (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
}

function Resolve-ServiceBinary {
    param([string]$Root)

    # One binary does all three jobs; --service is what tells it to be the service body.
    $packaged = Join-Path $Root 'AlocityLink.exe'
    if (Test-Path $packaged) { return "`"$packaged`" --service" }

    # Builds before the single-executable change shipped a separate service binary. An
    # installation upgraded in place may still have one, and it still works.
    $legacy = Join-Path $Root 'AlocityLinkService.exe'
    if (Test-Path $legacy) { return "`"$legacy`"" }

    $embedded = Join-Path $Root 'python\python.exe'
    if (Test-Path $embedded) {
        return "`"$embedded`" -m alocity_link.service.windows_service"
    }

    $python = (Get-Command python.exe -ErrorAction SilentlyContinue)
    if ($python) {
        return "`"$($python.Source)`" -m alocity_link.service.windows_service"
    }

    throw "Could not find AlocityLink.exe, a bundled python\python.exe, or python.exe on PATH under $Root."
}

Assert-Administrator

$root   = Resolve-InstallRoot
$binary = Resolve-ServiceBinary -Root $root

Write-Host ''
Write-Host "  Installation root : $root"
Write-Host "  Service binary    : $binary"
Write-Host ''

$existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "  $ServiceName is already installed. Stopping and removing it first…"
    if ($existing.Status -ne 'Stopped') {
        Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
        $existing.WaitForStatus('Stopped', '00:00:30')
    }
    & sc.exe delete $ServiceName | Out-Null
    Start-Sleep -Seconds 2
}

& sc.exe create $ServiceName binPath= $binary DisplayName= $DisplayName start= auto | Out-Null
if ($LASTEXITCODE -ne 0) { throw "sc.exe create failed with exit code $LASTEXITCODE." }

& sc.exe description $ServiceName $Description | Out-Null
& sc.exe failure $ServiceName reset= 86400 actions= restart/60000/restart/60000/restart/60000 | Out-Null

# The Service Control Manager starts processes in C:\Windows\System32, so the installation
# root is pinned into the service entry. Without it, "./logs" in config.json would resolve
# somewhere unhelpful.
$registryPath = "HKLM:\SYSTEM\CurrentControlSet\Services\$ServiceName"
New-ItemProperty -Path $registryPath -Name 'Environment' -PropertyType MultiString `
    -Value @("ALOCITY_LINK_HOME=$root") -Force | Out-Null

Write-Host '  Registered, set to start automatically at boot, and configured to restart'
Write-Host '  itself up to three times, sixty seconds apart, after a failure.'

if (-not $NoStart) {
    Write-Host ''
    Write-Host '  Starting…'
    Start-Service -Name $ServiceName
    Start-Sleep -Seconds 3
    $service = Get-Service -Name $ServiceName
    Write-Host "  $ServiceName is $($service.Status)."
    if ($service.Status -ne 'Running') {
        Write-Warning "The service did not reach Running. Run '.\AlocityLink.exe --once --dry-run' in a console to see the configuration error directly."
    }
}

Write-Host ''
Write-Host '  Done. Check it any time with:  sc.exe query AlocityLink'
Write-Host "  Activity log:  $(Join-Path $root 'logs\alocity_link.log')"
Write-Host ''
