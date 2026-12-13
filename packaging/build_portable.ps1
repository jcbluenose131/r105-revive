#Requires -Version 5.1
# Build the portable Windows package of R105-Revive Studio.
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

$Pyinstaller = Join-Path $Root '.venv\Scripts\pyinstaller.exe'
$Spec = Join-Path $Root 'packaging\r105_studio.spec'
$DistName = 'R105-Revive-Studio-Portable'
$DistDir = Join-Path $Root "dist\$DistName"
$Zip = Join-Path $Root "dist\$DistName-win64.zip"

if (-not (Test-Path -LiteralPath $Pyinstaller)) {
    throw "pyinstaller not found: $Pyinstaller (install the dev extras first)"
}

Write-Host "[1/4] PyInstaller onedir build"
& $Pyinstaller --noconfirm --clean $Spec
if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed with exit code $LASTEXITCODE" }

$Exe = Join-Path $DistDir 'R105-Revive-Studio.exe'
if (-not (Test-Path -LiteralPath $Exe)) { throw "executable missing: $Exe" }

Write-Host "[2/4] Bundle ffmpeg/ffprobe next to the executable when available"
$FfmpegDir = Join-Path $DistDir 'ffmpeg'
New-Item -ItemType Directory -Force -Path $FfmpegDir | Out-Null
foreach ($tool in @('ffmpeg', 'ffprobe')) {
    $found = Get-Command "$tool.exe" -ErrorAction SilentlyContinue
    if ($found) {
        Copy-Item -LiteralPath $found.Source -Destination (Join-Path $FfmpegDir "$tool.exe") -Force
        Write-Host "    bundled $($found.Source)"
    } else {
        Write-Host "    $tool.exe not found on PATH - the user must drop it into the ffmpeg folder"
    }
}

Write-Host "[3/4] Guard: a real .env must never ship"
$EnvFile = Join-Path $DistDir '.env'
if (Test-Path -LiteralPath $EnvFile) { Remove-Item -LiteralPath $EnvFile -Force }

Write-Host "[4/4] Zip"
if (Test-Path -LiteralPath $Zip) { Remove-Item -LiteralPath $Zip -Force }
Compress-Archive -Path $DistDir -DestinationPath $Zip -CompressionLevel Optimal

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($Zip)
try {
    $entries = $archive.Entries | ForEach-Object { $_.FullName }
    $leak = $entries | Where-Object { $_ -match '(^|[\\/])\.env$' }
    if ($leak) { throw "PRIVACY GUARD: .env found inside the zip: $($leak -join ', ')" }
    if (-not ($entries | Where-Object { $_ -match '(^|[\\/])\.env\.example$' })) {
        throw "unexpected: .env.example missing from the zip"
    }
    Write-Host "    zip entries: $($entries.Count), .env absent, .env.example present"
} finally {
    $archive.Dispose()
}

$exeMb = [math]::Round((Get-Item -LiteralPath $Exe).Length / 1MB, 2)
$zipMb = [math]::Round((Get-Item -LiteralPath $Zip).Length / 1MB, 2)
Write-Host "DONE exe=$exeMb MB zip=$zipMb MB"
Write-Host $Exe
Write-Host $Zip
