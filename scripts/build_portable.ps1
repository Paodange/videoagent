# 构建 Video Agent 便携安装包
# 用法: .\scripts\build_portable.ps1
# 要求:
#   - pyinstaller 已安装: pip install -e ".[packaging]"
#   - build\ffmpeg-vendor\ffmpeg.exe 和 ffprobe.exe 已就位（来自 gyan.dev 静态构建）
param(
    [string]$Version = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# 读取版本号
if (-not $Version) {
    $Version = (python -c "from video_agent import __version__; print(__version__)")
}
Write-Host "Building portable package version: $Version"

# 检查 FFmpeg 二进制是否存在
$FfmpegDir = "build\ffmpeg-vendor"
$FfmpegExe = Join-Path $FfmpegDir "ffmpeg.exe"
$FfprobeExe = Join-Path $FfmpegDir "ffprobe.exe"

if (-not (Test-Path $FfmpegExe)) {
    Write-Error "缺少 $FfmpegExe — 请从 gyan.dev/ffmpeg/builds/ 下载静态构建并将 ffmpeg.exe 放入 build\ffmpeg-vendor 目录"
    exit 1
}
if (-not (Test-Path $FfprobeExe)) {
    Write-Error "缺少 $FfprobeExe — 请从 gyan.dev/ffmpeg/builds/ 下载静态构建并将 ffprobe.exe 放入 build\ffmpeg-vendor 目录"
    exit 1
}

# 清理旧构建
$OutDir = "dist\video-agent-portable-$Version"
if (Test-Path $OutDir) { Remove-Item -Recurse -Force $OutDir }
if (Test-Path "dist\video-agent-portable-$Version.zip") {
    Remove-Item -Force "dist\video-agent-portable-$Version.zip"
}

# 1. 构建 CLI（onefile）
Write-Host "Step 1: Building video-agent.exe (onefile CLI)..."
pyinstaller installer\video-agent-cli.spec --distpath dist\pyinstaller-cli --workpath build\pyinstaller-cli --noconfirm
if ($LASTEXITCODE -ne 0) { Write-Error "CLI build failed"; exit 1 }

# 2. 构建 MCP 服务器（onedir）
Write-Host "Step 2: Building video-agent-mcp (onedir MCP server)..."
pyinstaller installer\video-agent-mcp.spec --distpath dist\pyinstaller-mcp --workpath build\pyinstaller-mcp --noconfirm
if ($LASTEXITCODE -ne 0) { Write-Error "MCP server build failed"; exit 1 }

# 3. 组装输出目录
Write-Host "Step 3: Assembling output directory..."
New-Item -ItemType Directory -Force $OutDir | Out-Null

# CLI onefile exe
Copy-Item "dist\pyinstaller-cli\video-agent.exe" $OutDir

# MCP onedir 内容全部展平到输出根目录
Copy-Item "dist\pyinstaller-mcp\video-agent-mcp\*" $OutDir -Recurse

# FFmpeg 二进制
Copy-Item $FfmpegExe $OutDir
Copy-Item $FfprobeExe $OutDir

# README
$ReadmeSrc = Get-Content "installer\README.txt.template" -Raw
$ReadmeOut = $ReadmeSrc -replace "\{version\}", $Version
Set-Content -Path "$OutDir\README.txt" -Value $ReadmeOut -Encoding UTF8

# 4. 压缩并输出 SHA256
Write-Host "Step 4: Compressing to ZIP and computing SHA256..."
$ZipPath = "dist\video-agent-portable-$Version.zip"
Compress-Archive -Path "$OutDir\*" -DestinationPath $ZipPath -Force
$Hash = (Get-FileHash $ZipPath -Algorithm SHA256).Hash
Write-Host ""
Write-Host "Build complete!"
Write-Host "  ZIP : $ZipPath"
Write-Host "  SHA256: $Hash"
