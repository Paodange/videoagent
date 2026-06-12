# Build Video Agent portable package
# Usage: .\scripts\build_portable.ps1
# Requirements:
#   - pyinstaller installed: pip install -e ".[packaging]"
#   - build\ffmpeg-vendor\ffmpeg.exe and ffprobe.exe present (gyan.dev static build)
param(
    [string]$Version = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Read version from package if not provided
if (-not $Version) {
    $VersionScript = "from video_agent import __version__; print(__version__)"
    $Version = & python -c $VersionScript
}
Write-Host "Building portable package version: $Version"

# Check FFmpeg binaries exist
$FfmpegDir = "build\ffmpeg-vendor"
$FfmpegExe = Join-Path $FfmpegDir "ffmpeg.exe"
$FfprobeExe = Join-Path $FfmpegDir "ffprobe.exe"

if (-not (Test-Path $FfmpegExe)) {
    Write-Error "Missing $FfmpegExe -- download gyan.dev static build and place ffmpeg.exe in build\ffmpeg-vendor"
    exit 1
}
if (-not (Test-Path $FfprobeExe)) {
    Write-Error "Missing $FfprobeExe -- download gyan.dev static build and place ffprobe.exe in build\ffmpeg-vendor"
    exit 1
}

# Clean previous build output
$OutDir = "dist\video-agent-portable-$Version"
if (Test-Path $OutDir) { Remove-Item -Recurse -Force $OutDir }
if (Test-Path "dist\video-agent-portable-$Version.zip") {
    Remove-Item -Force "dist\video-agent-portable-$Version.zip"
}

# Step 1: Build CLI (onefile)
Write-Host "Step 1: Building video-agent.exe (onefile CLI)..."
pyinstaller installer\video-agent-cli.spec --distpath dist\pyinstaller-cli --workpath build\pyinstaller-cli --noconfirm
if ($LASTEXITCODE -ne 0) { Write-Error "CLI build failed"; exit 1 }

# Step 2: Build MCP server (onedir)
Write-Host "Step 2: Building video-agent-mcp (onedir MCP server)..."
pyinstaller installer\video-agent-mcp.spec --distpath dist\pyinstaller-mcp --workpath build\pyinstaller-mcp --noconfirm
if ($LASTEXITCODE -ne 0) { Write-Error "MCP server build failed"; exit 1 }

# Step 3: Assemble output directory
Write-Host "Step 3: Assembling output directory..."
New-Item -ItemType Directory -Force $OutDir | Out-Null

# CLI onefile exe
Copy-Item "dist\pyinstaller-cli\video-agent.exe" $OutDir

# MCP onedir contents (flatten into output root)
Copy-Item "dist\pyinstaller-mcp\video-agent-mcp\*" $OutDir -Recurse

# FFmpeg binaries
Copy-Item $FfmpegExe $OutDir
Copy-Item $FfprobeExe $OutDir

# README (render version placeholder)
$ReadmeSrc = Get-Content "installer\README.txt.template" -Raw
$ReadmeOut = $ReadmeSrc -replace "\{version\}", $Version
Set-Content -Path "$OutDir\README.txt" -Value $ReadmeOut -Encoding UTF8

# Step 4: Compress and output SHA256
Write-Host "Step 4: Compressing to ZIP and computing SHA256..."
$ZipPath = "dist\video-agent-portable-$Version.zip"
Compress-Archive -Path "$OutDir\*" -DestinationPath $ZipPath -Force
$Hash = (Get-FileHash $ZipPath -Algorithm SHA256).Hash
Write-Host ""
Write-Host "Build complete!"
Write-Host "  ZIP : $ZipPath"
Write-Host "  SHA256: $Hash"
