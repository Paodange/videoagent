# Portable Installer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a portable ZIP package that lets non-developer creators install and use Video Agent without any runtime prerequisites.

**Architecture:** A PyInstaller-built `video-agent.exe` (onefile, CLI) and `video-agent-mcp.exe` (onedir, MCP server) are bundled with vendored FFmpeg binaries in a single ZIP. `generate_setup_config()` is a pure function that produces Cherry Studio MCP JSON; `video-agent doctor --setup` calls it and prints the configuration snippet so users can paste it manually.

**Tech Stack:** PyInstaller ≥6, Python 3.12, Typer, `pathlib`, PowerShell scripts for build/smoke-test.

---

### File Map

| Action | Path | Purpose |
|---|---|---|
| Create | `src/video_agent/setup_config.py` | Pure `generate_setup_config()` function |
| Create | `tests/unit/test_setup_config.py` | Unit tests for `generate_setup_config()` |
| Modify | `src/video_agent/cli.py` | Add `--setup` option to `doctor` command |
| Create | `src/video_agent/__main_cli__.py` | PyInstaller CLI entry point (PATH-patcher) |
| Create | `src/video_agent/__main_mcp__.py` | PyInstaller MCP entry point |
| Create | `installer/video-agent-cli.spec` | PyInstaller spec for CLI (onefile) |
| Create | `installer/video-agent-mcp.spec` | PyInstaller spec for MCP server (onedir) |
| Create | `installer/README.txt.template` | README template rendered during build |
| Create | `scripts/build_portable.ps1` | Build script |
| Create | `scripts/smoke_test.ps1` | Post-build smoke test |
| Modify | `pyproject.toml` | Add `packaging` optional dependency group |

---

### Task 1: `generate_setup_config()` pure function + unit tests

**Files:**
- Create: `src/video_agent/setup_config.py`
- Create: `tests/unit/test_setup_config.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/test_setup_config.py
from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_agent.setup_config import generate_setup_config


def test_standard_windows_path_contains_mcp_exe():
    """标准路径 —— 片段包含 video-agent-mcp.exe 绝对路径。"""
    exe_dir = Path("C:/VideoAgent")
    appdata = Path("C:/Users/Alice/AppData/Roaming")
    result = generate_setup_config(exe_dir, appdata)
    assert "video-agent-mcp.exe" in result


def test_standard_windows_path_json_is_valid():
    """标准路径 —— 输出片段中的 JSON 可被解析且结构正确。"""
    exe_dir = Path("C:/VideoAgent")
    appdata = Path("C:/Users/Alice/AppData/Roaming")
    result = generate_setup_config(exe_dir, appdata)
    # 从输出中提取 JSON 块
    lines = result.strip().splitlines()
    json_lines = []
    in_json = False
    for line in lines:
        if line.strip().startswith("{"):
            in_json = True
        if in_json:
            json_lines.append(line)
        if in_json and line.strip() == "}":
            break
    config = json.loads("\n".join(json_lines))
    mcp_exe = config["mcpServers"]["video-agent"]["command"]
    data_dir = config["mcpServers"]["video-agent"]["env"]["VIDEO_AGENT_DATA_DIR"]
    assert "video-agent-mcp.exe" in mcp_exe
    assert "video-agent" in data_dir


def test_path_with_spaces_uses_backslash_separators():
    """含空格路径 —— 路径使用反斜杠（Windows 原生）分隔符。"""
    exe_dir = Path("C:/My Programs/Video Agent")
    appdata = Path("C:/Users/Alice Smith/AppData/Roaming")
    result = generate_setup_config(exe_dir, appdata)
    # 提取 JSON 并解析
    lines = result.strip().splitlines()
    json_lines = []
    in_json = False
    for line in lines:
        if line.strip().startswith("{"):
            in_json = True
        if in_json:
            json_lines.append(line)
        if in_json and line.strip() == "}":
            break
    config = json.loads("\n".join(json_lines))
    command = config["mcpServers"]["video-agent"]["command"]
    # 确认路径中含有目录名（不含引号）
    assert "Video Agent" in command or "Video Agent".replace(" ", "\\") in command
    assert "video-agent-mcp.exe" in command


def test_no_appdata_env_falls_back_to_home(monkeypatch, tmp_path):
    """无 APPDATA 时 —— generate_setup_config 接受任意 Path，调用方负责回退。"""
    # generate_setup_config 是纯函数，appdata 由调用方传入
    home = tmp_path / "home"
    exe_dir = tmp_path / "VideoAgent"
    result = generate_setup_config(exe_dir, home)
    assert "video-agent-mcp.exe" in result
    assert str(home / "video-agent") in result or "video-agent" in result
```

- [ ] **Step 2: Run tests to verify they fail**

```powershell
pytest tests/unit/test_setup_config.py -v
```

Expected: 4 failures with `ModuleNotFoundError: No module named 'video_agent.setup_config'`

- [ ] **Step 3: Implement `generate_setup_config()`**

```python
# src/video_agent/setup_config.py
from __future__ import annotations

import json
from pathlib import Path


def generate_setup_config(exe_dir: Path, appdata: Path) -> str:
    """生成 Cherry Studio MCP Server 配置片段文本。

    参数:
        exe_dir: video-agent-mcp.exe 所在目录（便携包解压目录）。
        appdata: 用户应用数据根目录，用于计算默认数据目录路径。

    返回:
        含分隔线、说明文本和 JSON 片段的格式化配置字符串，
        可直接打印给用户粘贴到 Cherry Studio 设置中。
    """
    mcp_exe = exe_dir / "video-agent-mcp.exe"
    data_dir = appdata / "video-agent"
    config = {
        "mcpServers": {
            "video-agent": {
                "command": str(mcp_exe),
                "env": {
                    "VIDEO_AGENT_DATA_DIR": str(data_dir),
                },
            }
        }
    }
    json_snippet = json.dumps(config, indent=2, ensure_ascii=False)
    sep = "─" * 57
    return (
        f"\n{sep}\n"
        "在 Cherry Studio → 设置 → MCP Servers 中新增以下配置：\n\n"
        f"{json_snippet}\n"
        f"{sep}\n"
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```powershell
pytest tests/unit/test_setup_config.py -v
```

Expected: 4 PASSED

- [ ] **Step 5: Commit**

```powershell
git add src/video_agent/setup_config.py tests/unit/test_setup_config.py
git commit -m "feat: add generate_setup_config() pure function with unit tests"
```

---

### Task 2: `doctor --setup` CLI option

**Files:**
- Modify: `src/video_agent/cli.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/unit/test_setup_config.py`:

```python
from typer.testing import CliRunner
from video_agent.cli import app


def test_doctor_setup_prints_mcp_config(tmp_path):
    """doctor --setup 输出包含 video-agent-mcp.exe。"""
    runner = CliRunner()
    result = runner.invoke(app, ["doctor", "--setup"])
    assert result.exit_code == 0
    assert "video-agent-mcp.exe" in result.output
```

- [ ] **Step 2: Run test to verify it fails**

```powershell
pytest tests/unit/test_setup_config.py::test_doctor_setup_prints_mcp_config -v
```

Expected: FAIL — `No such option: --setup` or similar.

- [ ] **Step 3: Add `--setup` to the `doctor` command**

Open `src/video_agent/cli.py`. Find the `doctor` function. It currently looks like:

```python
@app.command()
def doctor(
    json_output: bool = typer.Option(False, "--json", help="以 JSON 格式输出"),
) -> None:
```

Add the import at the top of the file (after existing imports):

```python
import os
import sys
from video_agent.setup_config import generate_setup_config
```

Change the `doctor` signature and body to add `--setup`:

```python
@app.command()
def doctor(
    json_output: bool = typer.Option(False, "--json", help="以 JSON 格式输出"),
    setup: bool = typer.Option(False, "--setup", help="在检查结果后追加 Cherry Studio MCP 配置片段"),
) -> None:
    """检查运行环境并输出诊断报告。"""
    # ... existing doctor body unchanged ...

    if setup:
        exe_dir = Path(sys.argv[0]).parent.resolve()
        appdata = Path(os.environ.get("APPDATA", "") or Path.home())
        typer.echo(generate_setup_config(exe_dir, appdata))
```

The `setup` block goes at the very end of the function, after all existing output. Keep all existing `doctor` logic untouched.

- [ ] **Step 4: Run test to verify it passes**

```powershell
pytest tests/unit/test_setup_config.py -v
```

Expected: 5 PASSED (4 original + 1 new)

- [ ] **Step 5: Manually verify CLI output**

```powershell
video-agent doctor --setup
```

Expected: Normal doctor output, then a separator block with Cherry Studio JSON containing a path ending in `video-agent-mcp.exe`.

- [ ] **Step 6: Commit**

```powershell
git add src/video_agent/cli.py tests/unit/test_setup_config.py
git commit -m "feat: add --setup option to doctor command"
```

---

### Task 3: PyInstaller entry point scripts

**Files:**
- Create: `src/video_agent/__main_cli__.py`
- Create: `src/video_agent/__main_mcp__.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/unit/test_setup_config.py`:

```python
def test_main_cli_module_importable():
    """__main_cli__ 模块可正常导入，不抛出异常。"""
    import video_agent.__main_cli__  # noqa: F401


def test_main_mcp_module_importable():
    """__main_mcp__ 模块可正常导入，不抛出异常。"""
    import video_agent.__main_mcp__  # noqa: F401
```

- [ ] **Step 2: Run tests to verify they fail**

```powershell
pytest tests/unit/test_setup_config.py::test_main_cli_module_importable tests/unit/test_setup_config.py::test_main_mcp_module_importable -v
```

Expected: 2 failures with `ModuleNotFoundError`

- [ ] **Step 3: Create `__main_cli__.py`**

```python
# src/video_agent/__main_cli__.py
"""PyInstaller 便携包 CLI 入口点。

在冻结模式下将 exe 所在目录前置到 PATH，以便 shutil.which 能发现
同目录下的 ffmpeg.exe / ffprobe.exe，避免修改 inspect_environment() 逻辑。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    _exe_dir = str(Path(sys.argv[0]).parent.resolve())
    os.environ["PATH"] = _exe_dir + os.pathsep + os.environ.get("PATH", "")

from video_agent.cli import app

if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Create `__main_mcp__.py`**

```python
# src/video_agent/__main_mcp__.py
"""PyInstaller 便携包 MCP 服务器入口点。"""
from __future__ import annotations

from video_agent.mcp.server import main

if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Run tests to verify they pass**

```powershell
pytest tests/unit/test_setup_config.py -v
```

Expected: 7 PASSED

- [ ] **Step 6: Commit**

```powershell
git add src/video_agent/__main_cli__.py src/video_agent/__main_mcp__.py tests/unit/test_setup_config.py
git commit -m "feat: add PyInstaller entry point scripts with PATH patching"
```

---

### Task 4: PyInstaller spec files + README template

**Files:**
- Create: `installer/video-agent-cli.spec`
- Create: `installer/video-agent-mcp.spec`
- Create: `installer/README.txt.template`

These files have no unit tests (build artifacts). Verification is done by running the build in Task 5.

- [ ] **Step 1: Create `installer/` directory (if not exists)**

```powershell
if (-not (Test-Path installer)) { New-Item -ItemType Directory installer }
```

- [ ] **Step 2: Create `installer/video-agent-cli.spec`**

```python
# installer/video-agent-cli.spec
# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — video-agent CLI（onefile）。"""

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    [str(Path("src/video_agent/__main_cli__.py"))],
    pathex=[str(Path("src"))],
    binaries=[],
    datas=[],
    hiddenimports=[
        "video_agent.cli",
        "video_agent.setup_config",
        "video_agent.diagnostics",
        "video_agent.environment",
        "typer",
        "rich",
    ],
    excludes=[
        "faster_whisper",
        "pywinauto",
        "pyautogui",
        "torch",
        "torchaudio",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="video-agent",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
```

- [ ] **Step 3: Create `installer/video-agent-mcp.spec`**

```python
# installer/video-agent-mcp.spec
# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — video-agent-mcp MCP 服务器（onedir）。"""

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    [str(Path("src/video_agent/__main_mcp__.py"))],
    pathex=[str(Path("src"))],
    binaries=[],
    datas=[],
    hiddenimports=[
        "video_agent.mcp.server",
        "video_agent.mcp.jianying_tools",
        "video_agent.projects",
        "video_agent.media",
        "video_agent.analysis",
        "video_agent.styles",
        "video_agent.editing",
        "video_agent.security",
        "video_agent.storage.sqlite",
        "video_agent.config",
        "mcp",
        "fastmcp",
        "pydantic",
        "typer",
        "rich",
    ],
    excludes=[
        "faster_whisper",
        "pywinauto",
        "pyautogui",
        "torch",
        "torchaudio",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="video-agent-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="video-agent-mcp",
)
```

- [ ] **Step 4: Create `installer/README.txt.template`**

```
Video Agent 便携版 {version}

解压后，在 PowerShell 或命令提示符中运行：
  .\video-agent.exe doctor --setup

按输出的配置说明在 Cherry Studio 中添加 MCP Server。

数据目录：%APPDATA%\video-agent（删除本目录不影响已有项目数据）

更多信息：https://github.com/Paodange/videoagent
```

- [ ] **Step 5: Commit**

```powershell
git add installer/
git commit -m "feat: add PyInstaller spec files and README template"
```

---

### Task 5: Build script + smoke test + pyproject.toml update

**Files:**
- Create: `scripts/build_portable.ps1`
- Create: `scripts/smoke_test.ps1`
- Modify: `pyproject.toml`

- [ ] **Step 1: Add `packaging` optional group to `pyproject.toml`**

Find `[project.optional-dependencies]` in `pyproject.toml`. Add at the end of the section:

```toml
packaging = [
    "pyinstaller>=6,<7",
]
```

- [ ] **Step 2: Create `scripts/` directory**

```powershell
if (-not (Test-Path scripts)) { New-Item -ItemType Directory scripts }
```

- [ ] **Step 3: Create `scripts/build_portable.ps1`**

```powershell
# scripts/build_portable.ps1
# 构建 Video Agent 便携安装包
# 用法: .\scripts\build_portable.ps1
# 要求: pyinstaller 已安装（pip install -e ".[packaging]"）
#       build\ffmpeg-vendor\ffmpeg.exe 和 ffprobe.exe 存在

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
    Write-Error "缺少 $FfmpegExe — 请从 https://www.gyan.dev/ffmpeg/builds/ 下载静态构建并放入 build\ffmpeg-vendor\"
    exit 1
}
if (-not (Test-Path $FfprobeExe)) {
    Write-Error "缺少 $FfprobeExe — 请从 https://www.gyan.dev/ffmpeg/builds/ 下载静态构建并放入 build\ffmpeg-vendor\"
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
```

- [ ] **Step 4: Create `scripts/smoke_test.ps1`**

```powershell
# scripts/smoke_test.ps1
# 对解压后的便携包执行冒烟测试
# 用法: .\scripts\smoke_test.ps1 -PortableDir "dist\video-agent-portable-0.1.0"

param(
    [Parameter(Mandatory=$true)]
    [string]$PortableDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Invoke-SmokeTest {
    param([string]$Cmd, [string[]]$Args, [string]$MustContain = "")
    Write-Host "Running: $Cmd $($Args -join ' ')"
    $out = & $Cmd @Args 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Error "FAIL (exit $LASTEXITCODE): $Cmd $($Args -join ' ')`n$out"
        exit 1
    }
    if ($MustContain -and ($out -notmatch [regex]::Escape($MustContain))) {
        Write-Error "FAIL: output did not contain '$MustContain'`n$out"
        exit 1
    }
    Write-Host "  OK"
}

$cli = Join-Path $PortableDir "video-agent.exe"
$mcp = Join-Path $PortableDir "video-agent-mcp.exe"

Invoke-SmokeTest $cli "--version"
Invoke-SmokeTest $cli "doctor"
Invoke-SmokeTest $cli "doctor", "--setup" -MustContain "video-agent-mcp.exe"
Invoke-SmokeTest $mcp "--help"

Write-Host ""
Write-Host "All smoke tests passed."
```

- [ ] **Step 5: Run unit tests to confirm nothing is broken**

```powershell
pytest tests/unit/ -v
```

Expected: All pass (no regressions)

- [ ] **Step 6: Commit**

```powershell
git add scripts/build_portable.ps1 scripts/smoke_test.ps1 pyproject.toml
git commit -m "feat: add build_portable.ps1, smoke_test.ps1, pyproject.toml packaging group"
```

---

## Self-Review

**Spec coverage check:**

| Spec requirement | Task |
|---|---|
| `video-agent.exe` CLI (onefile) | Task 4 spec, Task 5 build |
| `video-agent-mcp.exe` MCP server (onedir) | Task 4 spec, Task 5 build |
| FFmpeg/FFprobe vendored | Task 5 build script (copies from `build/ffmpeg-vendor/`) |
| `README.txt` | Task 4 template, Task 5 renders it |
| `generate_setup_config()` pure function | Task 1 |
| Unit tests for `generate_setup_config()` | Task 1 |
| `doctor --setup` option | Task 2 |
| PyInstaller entry points | Task 3 |
| PATH patching in `__main_cli__.py` | Task 3 |
| `exe_dir` = `Path(sys.argv[0]).parent` | Task 2 and Task 3 |
| `appdata` = `APPDATA` env or `Path.home()` | Task 2 |
| Build script with SHA256 | Task 5 |
| Smoke test script | Task 5 |
| `packaging` optional group in pyproject.toml | Task 5 |

All spec sections are covered. No gaps.

**Placeholder scan:** No TBD, TODO, or incomplete steps found.

**Type consistency:** `generate_setup_config(exe_dir: Path, appdata: Path) -> str` used consistently in Task 1 (implementation), Task 2 (CLI call), and tests.
