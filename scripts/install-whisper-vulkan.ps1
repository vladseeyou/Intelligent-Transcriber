# Install a prebuilt whisper.cpp with the Vulkan backend (Windows x64).
#
# faster-whisper/CTranslate2 cannot use an AMD GPU on Windows, but whisper.cpp
# can through Vulkan. This script pins one known build of whisper-cli and
# verifies its SHA-256 before extracting it into tools/whisper-vulkan.
#
#   powershell -ExecutionPolicy Bypass -File scripts/install-whisper-vulkan.ps1
#
# Builds for other platforms: https://github.com/ggml-org/whisper.cpp
param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$version = "v1.4.0"
$url = "https://github.com/eviscerations/whisper-windows-mcp/releases/download/$version/whisper-vulkan-win-x64.zip"
$sha256 = "8913366B0D97764767BACAF73B23E433563AB97DEE6CE9550460A54215669DDB"

$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $root "tools\whisper-vulkan"
$cli = Join-Path $dest "whisper-cli.exe"

if ((Test-Path $cli) -and -not $Force) {
    Write-Host "whisper-cli already present: $cli"
    exit 0
}

$zip = Join-Path $env:TEMP "whisper-vulkan-$version.zip"
Write-Host "Downloading $url"
Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing

$actual = (Get-FileHash -Algorithm SHA256 $zip).Hash
if ($actual -ne $sha256) {
    Remove-Item $zip -Force
    throw "SHA-256 mismatch: expected $sha256, got $actual"
}

New-Item -ItemType Directory -Force $dest | Out-Null
Expand-Archive -Path $zip -DestinationPath $dest -Force
Remove-Item $zip -Force

if (-not (Test-Path $cli)) {
    throw "Archive extracted, but whisper-cli.exe was not found in $dest"
}

Write-Host "Installed: $cli"
Write-Host "GPU models are downloaded on first use into models/ggml/."
