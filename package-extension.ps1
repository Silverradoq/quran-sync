<#
.SYNOPSIS
    Packages the extension/ directory into a clean ZIP for GitHub Releases,
    Chrome Web Store, and Microsoft Edge Add-ons.

.EXAMPLE
    .\package-extension.ps1
#>
[CmdletBinding()]
param(
    [string]$OutputDir = (Join-Path $PSScriptRoot "dist")
)

$ErrorActionPreference = "Stop"

$ExtensionDir = Join-Path $PSScriptRoot "extension"
$ManifestPath = Join-Path $ExtensionDir "manifest.json"

if (-not (Test-Path $ManifestPath)) {
    Write-Error "manifest.json not found at '$ManifestPath'"
    exit 1
}

$Manifest = Get-Content $ManifestPath -Raw | ConvertFrom-Json
$Version = $Manifest.version
if (-not $Version) { $Version = "1.0.0" }

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$ZipPath = Join-Path $OutputDir "quran-sync-extension-v$Version.zip"
if (Test-Path $ZipPath) {
    Remove-Item -Force $ZipPath
}

# Compress contents of extension/ so manifest.json is at the root of the ZIP
Compress-Archive -Path (Join-Path $ExtensionDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal

$SizeKB = [math]::Round((Get-Item $ZipPath).Length / 1KB, 1)
Write-Host "Packaged extension successfully!" -ForegroundColor Green
Write-Host "  Version : v$Version"
Write-Host "  Output  : $ZipPath ($SizeKB KB)"
