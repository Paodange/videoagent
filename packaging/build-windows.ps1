param(
    [switch]$SkipInstaller,
    [string]$WhisperModel = "small",
    [string]$WhisperModelSource = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
if (-not $env:UV_CACHE_DIR) {
    $env:UV_CACHE_DIR = Join-Path $ProjectRoot ".uv-cache"
}

$ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source
$ffprobe = (Get-Command ffprobe -ErrorAction Stop).Source
$env:SUPERAGENT_FFMPEG = $ffmpeg
$env:SUPERAGENT_FFPROBE = $ffprobe

Write-Host "Installing locked build dependencies..."
uv sync --extra desktop --extra packaging

Write-Host "Building embedded React interface..."
npm --prefix "ui/SuperAgent.Desktop/WebApp" run build

Write-Host "Building packaged Python bridge and media tools..."
uv run pyinstaller packaging/superagent.spec --noconfirm --clean

$portable = Join-Path $ProjectRoot "dist\SuperAgent"
$bridge = Join-Path $portable "SuperAgent-Bridge.exe"
if (-not (Test-Path -LiteralPath $bridge)) {
    throw "PyInstaller build did not create SuperAgent-Bridge.exe"
}

Write-Host "Publishing self-contained WPF entry executable..."
$wpfPublish = Join-Path $ProjectRoot "build\wpf-portable"
dotnet publish "ui/SuperAgent.Desktop/Shell/SuperAgent.Desktop.csproj" `
    -c Release `
    -r win-x64 `
    --self-contained true `
    -p:PublishSingleFile=true `
    -p:IncludeNativeLibrariesForSelfExtract=true `
    -p:DebugType=None `
    -o $wpfPublish
Copy-Item -LiteralPath (Join-Path $wpfPublish "SuperAgent.Desktop.exe") `
    -Destination (Join-Path $portable "SuperAgent.exe") -Force
Copy-Item -LiteralPath (Join-Path $wpfPublish "web") `
    -Destination (Join-Path $portable "web") -Recurse -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "PORTABLE-README.txt") `
    -Destination (Join-Path $portable "README.txt") -Force

if (-not $WhisperModelSource) {
    $huggingFaceRoot = Join-Path $HOME ".cache\huggingface\hub\models--Systran--faster-whisper-$WhisperModel\snapshots"
    if (Test-Path -LiteralPath $huggingFaceRoot) {
        $WhisperModelSource = Get-ChildItem -LiteralPath $huggingFaceRoot -Directory |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "model.bin") } |
            Select-Object -First 1 -ExpandProperty FullName
    }
}
if (-not $WhisperModelSource -or -not (Test-Path -LiteralPath (Join-Path $WhisperModelSource "model.bin"))) {
    throw "未找到完整的 faster-whisper $WhisperModel 模型，请先下载或通过 -WhisperModelSource 指定目录"
}
$modelTarget = Join-Path $portable "models\whisper\$WhisperModel"
New-Item -ItemType Directory -Path $modelTarget -Force | Out-Null
Copy-Item -Path (Join-Path $WhisperModelSource "*") -Destination $modelTarget -Recurse -Force

Write-Host "Running packaged bridge smoke check..."
$bridgeStartInfo = [System.Diagnostics.ProcessStartInfo]::new()
$bridgeStartInfo.FileName = $bridge
$bridgeStartInfo.WorkingDirectory = $portable
$bridgeStartInfo.UseShellExecute = $false
$bridgeStartInfo.CreateNoWindow = $true
$bridgeStartInfo.RedirectStandardInput = $true
$bridgeStartInfo.RedirectStandardOutput = $true
$bridgeStartInfo.RedirectStandardError = $true
$bridgeProcess = [System.Diagnostics.Process]::Start($bridgeStartInfo)
try {
    $bridgeProcess.StandardInput.WriteLine('{"id":"packaging-smoke","method":"health","params":{}}')
    $bridgeProcess.StandardInput.Flush()
    $bridgeResponseTask = $bridgeProcess.StandardOutput.ReadLineAsync()
    if (-not $bridgeResponseTask.Wait([TimeSpan]::FromSeconds(30))) {
        throw "Packaged desktop bridge smoke check timed out"
    }
    $bridgeResponse = $bridgeResponseTask.Result | ConvertFrom-Json
    if (-not $bridgeResponse.ok -or $bridgeResponse.result.protocol_version -ne 1) {
        throw "Packaged desktop bridge smoke check failed"
    }
} finally {
    if (-not $bridgeProcess.HasExited) {
        $bridgeProcess.Kill()
    }
    $bridgeProcess.Dispose()
}

$zipPath = Join-Path $ProjectRoot "dist\SuperAgent-Portable-win-x64.zip"
if (Test-Path -LiteralPath $zipPath) {
    Remove-Item -LiteralPath $zipPath -Force
}
Compress-Archive -LiteralPath $portable -DestinationPath $zipPath -CompressionLevel Optimal
Write-Host "Portable package complete: $zipPath"

if ($SkipInstaller) {
    exit 0
}

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) {
    Write-Warning "Inno Setup 6 was not found. Portable ZIP is ready."
    exit 0
}
Write-Host "Building optional Windows installer..."
& $iscc.Source "packaging\superagent.iss"
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup build failed"
}
