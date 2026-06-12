# 对解压后的便携包执行冒烟测试
# 用法: .\scripts\smoke_test.ps1 -PortableDir "dist\video-agent-portable-0.1.0"
param(
    [Parameter(Mandatory=$true)]
    [string]$PortableDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Invoke-SmokeTest {
    param([string]$Exe, [string[]]$Args, [string]$MustContain = "")
    Write-Host "Running: $Exe $($Args -join ' ')"
    $out = & $Exe @Args 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Error "FAIL (exit $LASTEXITCODE): $Exe $($Args -join ' ')`n$out"
        exit 1
    }
    if ($MustContain -and ($out -notmatch [regex]::Escape($MustContain))) {
        Write-Error "FAIL: output did not contain '$MustContain'`n$out"
        exit 1
    }
    Write-Host "  OK"
}

$Cli = Join-Path $PortableDir "video-agent.exe"
$Mcp = Join-Path $PortableDir "video-agent-mcp.exe"

Invoke-SmokeTest $Cli @("--version")
Invoke-SmokeTest $Cli @("doctor")
Invoke-SmokeTest $Cli @("doctor", "--setup") -MustContain "video-agent-mcp.exe"
Invoke-SmokeTest $Mcp @("--help")

Write-Host ""
Write-Host "All smoke tests passed."
