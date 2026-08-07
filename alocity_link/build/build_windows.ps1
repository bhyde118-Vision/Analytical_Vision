<#
.SYNOPSIS
    Builds the Windows release of Alocity Link.

.DESCRIPTION
    Creates a clean build virtual environment, installs the dependencies, generates the
    icon, runs PyInstaller, and assembles a deployable folder:

        dist\AlocityLink\
          AlocityLink.exe            the desktop application
          alocity-link.exe           the command line
          AlocityLinkService.exe     the Windows Service body
          config.example.json        annotated template
          sample_data\               a sample export
          docs\                      installer, operations and configuration guides
          service\                   install_service.ps1 / uninstall_service.ps1
          run.bat  gui.bat  api_tester.bat

    Deploying is copying that folder. Nothing is installed system-wide on the target
    machine; there is no build step and no dependency resolution there.

.PARAMETER SkipTests
    Do not run the unit tests before building.

.PARAMETER Zip
    Also produce dist\AlocityLink-<version>-win64.zip.

.EXAMPLE
    .\build\build_windows.ps1 -Zip
#>

[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$Zip
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $root

function Write-Step { param([string]$Text) Write-Host "`n  ==> $Text" -ForegroundColor Cyan }

try {
    Write-Step 'Checking Python'
    $python = (Get-Command python.exe -ErrorAction SilentlyContinue)
    if (-not $python) { throw 'python.exe was not found on PATH. Install Python 3.11 or 3.12 first.' }
    & python.exe --version

    $venv = Join-Path $root '.buildvenv'
    if (-not (Test-Path $venv)) {
        Write-Step 'Creating the build virtual environment'
        & python.exe -m venv $venv
    }
    $venvPython = Join-Path $venv 'Scripts\python.exe'

    Write-Step 'Installing dependencies'
    & $venvPython -m pip install --upgrade pip --quiet
    & $venvPython -m pip install -r (Join-Path $root 'requirements.txt') --quiet
    & $venvPython -m pip install pyinstaller pytest --quiet

    if (-not $SkipTests) {
        Write-Step 'Running the unit tests'
        $env:PYTHONPATH = Join-Path $root 'src'
        & $venvPython -m pytest -q
        if ($LASTEXITCODE -ne 0) { throw 'Tests failed — build stopped.' }
    }

    Write-Step 'Generating the application icon'
    $env:PYTHONPATH = Join-Path $root 'src'
    & $venvPython -m alocity_link.branding.generate_icon

    Write-Step 'Cleaning previous output'
    foreach ($folder in @('build\pyi', 'dist')) {
        $path = Join-Path $root $folder
        if (Test-Path $path) { Remove-Item $path -Recurse -Force }
    }

    Write-Step 'Running PyInstaller (this takes a few minutes)'
    & $venvPython -m PyInstaller (Join-Path $root 'build\alocity_link.spec') `
        --noconfirm --distpath (Join-Path $root 'dist') --workpath (Join-Path $root 'build\pyi')
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }

    $out = Join-Path $root 'dist\AlocityLink'
    if (-not (Test-Path $out)) { throw "Expected output folder not found: $out" }

    Write-Step 'Assembling the deployable folder'
    Copy-Item (Join-Path $root 'config.example.json') $out -Force -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $root 'README.md') $out -Force
    Copy-Item (Join-Path $root 'sample_data') $out -Recurse -Force
    Copy-Item (Join-Path $root 'docs') $out -Recurse -Force

    $serviceOut = Join-Path $out 'service'
    New-Item -ItemType Directory -Path $serviceOut -Force | Out-Null
    Copy-Item (Join-Path $root 'src\alocity_link\service\*.ps1') $serviceOut -Force

    New-Item -ItemType Directory -Path (Join-Path $out 'branding') -Force | Out-Null
    Set-Content -Path (Join-Path $out 'branding\PUT_OFFICIAL_ICON_HERE.txt') -Encoding UTF8 -Value @'
Drop Alocity's official icon in this folder as alocity.ico (or alocity.png) and the
application picks it up at next launch, in preference to the generated mark. Nothing
needs to be rebuilt.
'@

    foreach ($batch in @('run.bat', 'gui.bat', 'api_tester.bat')) {
        $source = Join-Path $root $batch
        if (Test-Path $source) { Copy-Item $source $out -Force }
    }

    $version = (Select-String -Path (Join-Path $root 'src\alocity_link\__init__.py') `
        -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value

    Write-Step 'Smoke-testing the packaged command line'
    & (Join-Path $out 'alocity-link.exe') --version
    if ($LASTEXITCODE -ne 0) { throw 'The packaged executable did not run.' }

    if ($Zip) {
        Write-Step 'Compressing'
        $archive = Join-Path $root "dist\AlocityLink-$version-win64.zip"
        if (Test-Path $archive) { Remove-Item $archive -Force }
        Compress-Archive -Path $out -DestinationPath $archive
        Write-Host "  Archive: $archive"
    }

    $size = '{0:N0} MB' -f ((Get-ChildItem $out -Recurse | Measure-Object Length -Sum).Sum / 1MB)
    Write-Host ''
    Write-Host "  Build complete — Alocity Link $version" -ForegroundColor Green
    Write-Host "  Folder: $out   ($size)"
    Write-Host ''
    Write-Host '  Next steps on the target machine:'
    Write-Host '    1. Copy the folder, e.g. to C:\AlocityLink'
    Write-Host '    2. Run AlocityLink.exe and fill in Settings (or edit config.json)'
    Write-Host '    3. Dry-run once:  alocity-link.exe --once --dry-run'
    Write-Host '    4. Install the service from the Service tab, or service\install_service.ps1'
    Write-Host ''
}
finally {
    Pop-Location
}
