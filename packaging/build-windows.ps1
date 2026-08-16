param(
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source
$ffprobe = (Get-Command ffprobe -ErrorAction Stop).Source
$env:SUPERAGENT_FFMPEG = $ffmpeg
$env:SUPERAGENT_FFPROBE = $ffprobe

Write-Host "Installing build dependencies..."
uv sync --extra desktop --extra packaging

Write-Host "Building portable SuperAgent directory..."
uv run pyinstaller packaging/superagent.spec --noconfirm --clean

$portable = Join-Path $ProjectRoot "dist\SuperAgent"
if (-not (Test-Path (Join-Path $portable "SuperAgent.exe"))) {
    throw "PyInstaller build did not create SuperAgent.exe"
}

Write-Host "Running packaged desktop bridge smoke check..."
$bridgeStartInfo = [System.Diagnostics.ProcessStartInfo]::new()
$bridgeStartInfo.FileName = Join-Path $portable "SuperAgent-Bridge.exe"
$bridgeStartInfo.UseShellExecute = $false
$bridgeStartInfo.CreateNoWindow = $true
$bridgeStartInfo.RedirectStandardInput = $true
$bridgeStartInfo.RedirectStandardOutput = $true
$bridgeStartInfo.RedirectStandardError = $true
$utf8WithoutBom = [System.Text.UTF8Encoding]::new($false)
$bridgeStartInfo.StandardInputEncoding = $utf8WithoutBom
$bridgeStartInfo.StandardOutputEncoding = $utf8WithoutBom
$bridgeStartInfo.StandardErrorEncoding = $utf8WithoutBom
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
        $bridgeProcess.Kill($true)
    }
    $bridgeProcess.Dispose()
}

if ($SkipInstaller) {
    Write-Host "Portable build complete: $portable"
    exit 0
}

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    )
    $isccPath = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
} else {
    $isccPath = $iscc.Source
}
if (-not $isccPath) {
    Write-Warning "Inno Setup 6 was not found. Portable build is ready; install Inno Setup and rerun to create Setup.exe."
    exit 0
}

Write-Host "Building Windows installer..."
& $isccPath "packaging\superagent.iss"
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup build failed"
}
Write-Host "Installer build complete: dist\installer"
