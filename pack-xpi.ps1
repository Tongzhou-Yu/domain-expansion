$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$plugin = Join-Path $root "plugin"
$xpi = Join-Path $root "domain-expansion.xpi"
$zip = "C:\Users\yuu\AppData\Local\Programs\MiKTeX\miktex\bin\x64\zip.exe"
$py = "C:\Users\yuu\AppData\Roaming\uv\tools\zotero-mcp-server\Scripts\python.exe"

$iconDir = Join-Path $plugin "icons"
$iconPng = Join-Path $iconDir "crosshair.png"
if (-not (Test-Path $iconPng)) {
    New-Item -ItemType Directory -Force -Path $iconDir | Out-Null
    & $py -c @"
from PIL import Image, ImageDraw
s = 96
img = Image.new('RGBA', (s, s), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
c = s // 2
d.line([(c, 8), (c, s - 8)], fill=(80, 80, 80, 255), width=4)
d.line([(8, c), (s - 8, c)], fill=(80, 80, 80, 255), width=4)
d.ellipse([c - 20, c - 20, c + 20, c + 20], outline=(80, 80, 80, 255), width=4)
img.save(r'$iconPng')
"@
}

$staging = Join-Path $env:TEMP "de-xpi-staging"
if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
New-Item -ItemType Directory -Force -Path $staging | Out-Null
Copy-Item (Join-Path $plugin "manifest.json") $staging
Copy-Item (Join-Path $plugin "bootstrap.js") $staging
New-Item -ItemType Directory -Force -Path (Join-Path $staging "icons") | Out-Null
Copy-Item (Join-Path $plugin "icons\crosshair.png") (Join-Path $staging "icons\crosshair.png")
Copy-Item (Join-Path $plugin "icons\crosshair.svg") (Join-Path $staging "icons\crosshair.svg")

if (Test-Path $xpi) { Remove-Item $xpi -Force }
Push-Location $staging
& $zip -X $xpi manifest.json bootstrap.js icons/crosshair.png icons/crosshair.svg
Pop-Location
Remove-Item $staging -Recurse -Force

Write-Host "Built $xpi ($((Get-Item $xpi).Length) bytes)"
