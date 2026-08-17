$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$zoteroData = if ($args[0]) { $args[0] } else { Join-Path $env:USERPROFILE "Zotero" }
$deDir = Join-Path $zoteroData "domain-expansion"
$rootUnix = ($root -replace '\\', '/')

New-Item -ItemType Directory -Force -Path $deDir | Out-Null

$configDest = Join-Path $deDir "config.yaml"
if (-not (Test-Path $configDest)) {
    $example = @"
engine_dir: "$rootUnix/engine"
python: "python"
env_file: "$rootUnix/.env"
maps_dir: "$rootUnix/maps"
"@
    Set-Content -Path $configDest -Value $example -Encoding UTF8NoBOM
    Write-Host "Created $configDest"
} else {
    Write-Host "Config exists: $configDest"
}

Write-Host ""
Write-Host "Edit $configDest :"
Write-Host "  - env_file -> your .env with ZOTERO_API_KEY"
Write-Host "  - python   -> full path if needed"
Write-Host "Then: pack-xpi.ps1 -> install domain-expansion.xpi"
