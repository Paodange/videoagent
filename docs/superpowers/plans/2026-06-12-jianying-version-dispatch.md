# Jianying Version Dispatch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 自动检测剪映版本，旧版（< 6.0.0）直接写入明文草稿，新版（>= 6.0.0）走现有 UI 自动化路径。

**Architecture:** 新增 `version.py`（版本检测）和 `direct_draft.py`（pyJianYingDraft 封装），工厂函数在 `__init__.py`，MCP 工具层根据工厂返回值分支执行。diagnostics 新增版本字段。

**Tech Stack:** Python 3.12+, ctypes (Windows 文件版本读取), pyJianYingDraft (可选依赖，延迟导入), pytest, monkeypatch

---

### 文件结构

**新建：**
- `src/video_agent/adapters/jianying/version.py` — `JianyingVersionInfo`, `detect_jianying_version`, `draft_project_path`
- `src/video_agent/adapters/jianying/direct_draft.py` — `DirectDraftError`, `DirectDraftWriter`
- `tests/unit/test_jianying_version.py`
- `tests/unit/test_jianying_direct_draft.py`

**修改：**
- `src/video_agent/adapters/jianying/__init__.py` — 导出新符号，新增 `create_jianying_exporter`
- `src/video_agent/adapters/jianying/task.py` — `_draft_project_path` 委托给 `version.draft_project_path`
- `src/video_agent/mcp/jianying_tools.py` — 分支执行逻辑
- `src/video_agent/diagnostics.py` — jianying 新增版本字段
- `pyproject.toml` — `jianying-legacy` 可选依赖 + pytest marker
- `tests/unit/test_diagnostics.py` — 新增字段断言
- `tests/unit/test_mcp_jianying.py` — 版本分支测试

---

### Task 1: `version.py` — JianyingVersionInfo 数据类和检测函数

**Files:**
- Create: `src/video_agent/adapters/jianying/version.py`
- Test: `tests/unit/test_jianying_version.py`

- [ ] **Step 1: 编写失败测试（版本检测核心场景）**

```python
# tests/unit/test_jianying_version.py
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from video_agent.adapters.jianying.version import (
    JianyingVersionInfo,
    detect_jianying_version,
    draft_project_path,
)


def test_version_info_supports_direct_write_when_not_encrypted():
    info = JianyingVersionInfo(
        version=(5, 9, 0),
        encrypted_drafts=False,
        detection_method="executable",
        executable_path=Path("JianyingPro.exe"),
    )
    assert info.supports_direct_write is True


def test_version_info_no_direct_write_when_encrypted():
    info = JianyingVersionInfo(
        version=(10, 7, 0),
        encrypted_drafts=True,
        detection_method="executable",
        executable_path=Path("JianyingPro.exe"),
    )
    assert info.supports_direct_write is False


def test_detect_returns_unknown_on_non_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    info = detect_jianying_version(
        executable_path=Path("/nonexistent/JianyingPro.exe"),
        draft_root=Path("/nonexistent/drafts"),
    )
    assert info.detection_method == "unknown"
    assert info.encrypted_drafts is True
    assert info.version is None


def test_detect_reads_version_from_exe_below_threshold(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"
    exe.write_bytes(b"fake_exe")

    with patch("video_agent.adapters.jianying.version._read_exe_version", return_value=(5, 9, 0)):
        info = detect_jianying_version(executable_path=exe, draft_root=tmp_path / "drafts")

    assert info.version == (5, 9, 0)
    assert info.encrypted_drafts is False
    assert info.detection_method == "executable"
    assert info.supports_direct_write is True


def test_detect_reads_version_from_exe_at_threshold(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"
    exe.write_bytes(b"fake_exe")

    with patch("video_agent.adapters.jianying.version._read_exe_version", return_value=(6, 0, 0)):
        info = detect_jianying_version(executable_path=exe, draft_root=tmp_path / "drafts")

    assert info.version == (6, 0, 0)
    assert info.encrypted_drafts is True
    assert info.detection_method == "executable"
    assert info.supports_direct_write is False


def test_detect_falls_back_to_plaintext_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"  # 不创建文件，exe 检测失败
    draft_root = tmp_path / "drafts"
    (draft_root / "my-project").mkdir(parents=True)
    (draft_root / "my-project" / "draft_content.json").write_bytes(b'{"segments": []}')

    info = detect_jianying_version(executable_path=exe, draft_root=draft_root)

    assert info.detection_method == "draft_content"
    assert info.encrypted_drafts is False
    assert info.version is None


def test_detect_falls_back_to_encrypted_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"
    draft_root = tmp_path / "drafts"
    (draft_root / "my-project").mkdir(parents=True)
    (draft_root / "my-project" / "draft_content.json").write_bytes(b"\x00encrypted_binary_content")

    info = detect_jianying_version(executable_path=exe, draft_root=draft_root)

    assert info.detection_method == "draft_content"
    assert info.encrypted_drafts is True


def test_detect_returns_unknown_when_both_steps_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    info = detect_jianying_version(
        executable_path=tmp_path / "missing.exe",
        draft_root=tmp_path / "empty_drafts",
    )
    assert info.detection_method == "unknown"
    assert info.encrypted_drafts is True


def test_draft_project_path_rejects_path_traversal(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")
    with pytest.raises(RuntimeError, match="不能包含路径"):
        draft_project_path("../其他草稿")


def test_draft_project_path_returns_correct_path(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")
    result = draft_project_path("我的草稿")
    assert result.name == "我的草稿"
    assert "JianyingPro" in str(result)
    assert "com.lveditor.draft" in str(result)
```

- [ ] **Step 2: 确认测试失败**

```
pytest tests/unit/test_jianying_version.py -v
```

预期：`ModuleNotFoundError: No module named 'video_agent.adapters.jianying.version'`

- [ ] **Step 3: 实现 `version.py`**

```python
# src/video_agent/adapters/jianying/version.py
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class JianyingVersionInfo:
    """剪映版本与草稿加密状态检测结果。"""

    version: tuple[int, int, int] | None
    encrypted_drafts: bool
    detection_method: str  # "executable" | "draft_content" | "unknown"
    executable_path: Path | None

    @property
    def supports_direct_write(self) -> bool:
        """草稿未加密时返回 True，可使用 pyJianYingDraft 直写。"""
        return not self.encrypted_drafts


_ENCRYPTION_THRESHOLD = (6, 0, 0)


def draft_project_path(project_name: str) -> Path:
    """解析 Windows 剪映原生草稿目录。

    参数:
        project_name: 目标草稿名称。

    返回:
        Windows 剪映标准草稿根目录下的目标草稿路径。

    异常:
        RuntimeError: 草稿名称不合法或无法获得本地应用数据目录时抛出。
    """
    if Path(project_name).name != project_name:
        raise RuntimeError("目标草稿名称不能包含路径")
    if not (local := os.environ.get("LOCALAPPDATA")):
        raise RuntimeError("无法获得 LOCALAPPDATA，不能定位剪映原生草稿")
    return Path(local) / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft" / project_name


def _default_executable_path() -> Path:
    """返回剪映可执行文件的默认路径。"""
    return Path(os.environ.get("LOCALAPPDATA", "")) / "JianyingPro" / "JianyingPro.exe"


def _default_draft_root() -> Path:
    """返回剪映草稿根目录的默认路径。"""
    return (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "JianyingPro"
        / "User Data"
        / "Projects"
        / "com.lveditor.draft"
    )


def _read_exe_version(path: Path) -> tuple[int, int, int] | None:
    """通过 ctypes 读取 Windows PE 文件的版本号。

    参数:
        path: 可执行文件路径。

    返回:
        (major, minor, patch) 三元组，读取失败时返回 None。
    """
    try:
        import ctypes

        str_path = str(path)
        size = ctypes.windll.version.GetFileVersionInfoSizeW(str_path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(str_path, None, size, buf):
            return None
        p_fixed = ctypes.c_void_p()
        n_fixed = ctypes.c_uint()
        if not ctypes.windll.version.VerQueryValueW(buf, "\\", ctypes.byref(p_fixed), ctypes.byref(n_fixed)):
            return None

        class _VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", ctypes.c_uint32),
                ("dwStrucVersion", ctypes.c_uint32),
                ("dwFileVersionMS", ctypes.c_uint32),
                ("dwFileVersionLS", ctypes.c_uint32),
                ("dwProductVersionMS", ctypes.c_uint32),
                ("dwProductVersionLS", ctypes.c_uint32),
                ("dwFileFlagsMask", ctypes.c_uint32),
                ("dwFileFlags", ctypes.c_uint32),
                ("dwFileOS", ctypes.c_uint32),
                ("dwFileType", ctypes.c_uint32),
                ("dwFileSubtype", ctypes.c_uint32),
                ("dwFileDateMS", ctypes.c_uint32),
                ("dwFileDateLS", ctypes.c_uint32),
            ]

        info = ctypes.cast(p_fixed, ctypes.POINTER(_VS_FIXEDFILEINFO)).contents
        major = info.dwFileVersionMS >> 16
        minor = info.dwFileVersionMS & 0xFFFF
        patch = info.dwFileVersionLS >> 16
        return (major, minor, patch)
    except Exception:
        return None


def _check_draft_encrypted(draft_root: Path) -> bool | None:
    """扫描草稿根目录下任意 draft_content.json，检查首字节是否为 '{'。

    参数:
        draft_root: 剪映草稿根目录。

    返回:
        True = 加密（首字节非 {），False = 明文（首字节为 {），None = 无草稿可查。
    """
    try:
        for json_file in draft_root.glob("*/draft_content.json"):
            if json_file.is_file():
                first = json_file.read_bytes()[:1]
                if first:
                    return first != b"{"
        return None
    except Exception:
        return None


def detect_jianying_version(
    *,
    executable_path: Path | None = None,
    draft_root: Path | None = None,
) -> JianyingVersionInfo:
    """检测本机剪映版本和草稿加密状态。所有异常内部捕获，从不向外抛出。

    参数:
        executable_path: 注入测试用的剪映可执行文件路径；None 时使用真实路径。
        draft_root: 注入测试用的草稿根目录；None 时使用真实目录。

    返回:
        包含版本号、加密状态和检测方法的 JianyingVersionInfo。
    """
    if sys.platform != "win32":
        return JianyingVersionInfo(
            version=None,
            encrypted_drafts=True,
            detection_method="unknown",
            executable_path=None,
        )

    exe = executable_path if executable_path is not None else _default_executable_path()
    root = draft_root if draft_root is not None else _default_draft_root()

    if exe.is_file():
        ver = _read_exe_version(exe)
        if ver is not None:
            return JianyingVersionInfo(
                version=ver,
                encrypted_drafts=ver >= _ENCRYPTION_THRESHOLD,
                detection_method="executable",
                executable_path=exe,
            )

    encrypted = _check_draft_encrypted(root)
    if encrypted is not None:
        return JianyingVersionInfo(
            version=None,
            encrypted_drafts=encrypted,
            detection_method="draft_content",
            executable_path=None,
        )

    return JianyingVersionInfo(
        version=None,
        encrypted_drafts=True,
        detection_method="unknown",
        executable_path=None,
    )
```

- [ ] **Step 4: 运行测试确认通过**

```
pytest tests/unit/test_jianying_version.py -v
```

预期：所有测试 PASS

- [ ] **Step 5: 提交**

```bash
git add src/video_agent/adapters/jianying/version.py tests/unit/test_jianying_version.py
git commit -m "feat: add JianyingVersionInfo and detect_jianying_version"
```

---

### Task 2: 更新 `task.py` — 委托 `draft_project_path`

**Files:**
- Modify: `src/video_agent/adapters/jianying/task.py:26-42`
- No test changes needed — existing test still imports `_draft_project_path` from `task.py`

- [ ] **Step 1: 运行现有 task 测试确认基线**

```
pytest tests/unit/test_jianying_task.py -v
```

预期：所有测试 PASS

- [ ] **Step 2: 修改 `task.py` 中 `_draft_project_path` 委托给 `version.draft_project_path`**

找到 `task.py` 第 26-42 行的 `_draft_project_path` 函数，替换为：

```python
def _draft_project_path(project_name: str) -> Path:
    """解析 Windows 剪映原生草稿目录。

    参数:
        project_name: 目标草稿名称。

    返回:
        Windows 剪映标准草稿根目录下的目标草稿路径。

    异常:
        JianyingTaskError: 草稿名称不合法或无法获得本地应用数据目录时抛出。
    """
    try:
        from video_agent.adapters.jianying.version import draft_project_path

        return draft_project_path(project_name)
    except RuntimeError as exc:
        raise JianyingTaskError(str(exc)) from exc
```

- [ ] **Step 3: 运行现有 task 测试确认不退化**

```
pytest tests/unit/test_jianying_task.py -v
```

预期：所有测试 PASS（包括 `test_default_draft_path_rejects_path_traversal`）

- [ ] **Step 4: 提交**

```bash
git add src/video_agent/adapters/jianying/task.py
git commit -m "refactor: delegate _draft_project_path to version.draft_project_path"
```

---

### Task 3: `direct_draft.py` — DirectDraftWriter

**Files:**
- Create: `src/video_agent/adapters/jianying/direct_draft.py`
- Test: `tests/unit/test_jianying_direct_draft.py`

- [ ] **Step 1: 编写失败测试**

```python
# tests/unit/test_jianying_direct_draft.py
from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest

from video_agent.adapters.jianying.direct_draft import DirectDraftError, DirectDraftWriter
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def _make_timeline(tmp_path: Path) -> Timeline:
    """创建有效的单轨测试时间线。"""
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    return Timeline(
        id="test-tl",
        canvas=Canvas(width=1920, height=1080, fps=30),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(
                        id="c1",
                        source=source,
                        timeline_start_ms=0,
                        duration_ms=2000,
                    )
                ],
            )
        ],
    )


def _make_mock_draft_lib():
    """构建最小 pyJianYingDraft 模拟库。"""
    lib = MagicMock()
    script_instance = MagicMock()
    lib.Script_file.return_value = script_instance
    return lib


def test_write_creates_draft_directory(tmp_path):
    """正常时间线应在草稿根目录下创建以草稿名命名的目录。"""
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    timeline = _make_timeline(tmp_path)
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        result = writer.write(timeline, "我的草稿")

    assert result == draft_root / "我的草稿"
    assert result.is_dir()
    mock_lib.Script_file.assert_called_once()


def test_write_raises_when_draft_exists(tmp_path):
    """草稿目录已存在时抛出 DirectDraftError。"""
    draft_root = tmp_path / "drafts"
    existing = draft_root / "已有草稿"
    existing.mkdir(parents=True)
    timeline = _make_timeline(tmp_path)
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="已存在"):
            writer.write(timeline, "已有草稿")


def test_write_raises_when_lib_not_installed(tmp_path):
    """pyJianYingDraft 未安装时抛出含安装指引的 DirectDraftError。"""
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    timeline = _make_timeline(tmp_path)

    def _raise_import_error():
        raise ImportError("No module named 'pyJianYingDraft'")

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", side_effect=_raise_import_error):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="jianying-legacy"):
            writer.write(timeline, "我的草稿")


def test_write_raises_on_multi_video_track(tmp_path):
    """多视频轨时间线应抛出 DirectDraftError。"""
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    timeline = Timeline(
        id="multi-track",
        canvas=Canvas(width=1920, height=1080, fps=30),
        tracks=[
            Track(
                id="video-1",
                type=TrackType.VIDEO,
                clips=[Clip(id="c1", source=source, timeline_start_ms=0, duration_ms=1000)],
            ),
            Track(
                id="video-2",
                type=TrackType.VIDEO,
                clips=[Clip(id="c2", source=source, timeline_start_ms=0, duration_ms=1000)],
            ),
        ],
    )
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="单条视频轨"):
            writer.write(timeline, "我的草稿")


def test_write_raises_on_video_gap(tmp_path):
    """视频片段有空隙时抛出 DirectDraftError。"""
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    timeline = Timeline(
        id="gap-timeline",
        canvas=Canvas(width=1920, height=1080, fps=30),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(id="c1", source=source, timeline_start_ms=0, duration_ms=1000),
                    Clip(id="c2", source=source, timeline_start_ms=2000, duration_ms=1000),  # gap at 1000ms
                ],
            )
        ],
    )
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="空隙"):
            writer.write(timeline, "我的草稿")
```

- [ ] **Step 2: 确认测试失败**

```
pytest tests/unit/test_jianying_direct_draft.py -v
```

预期：`ModuleNotFoundError: No module named 'video_agent.adapters.jianying.direct_draft'`

- [ ] **Step 3: 实现 `direct_draft.py`**

```python
# src/video_agent/adapters/jianying/direct_draft.py
from __future__ import annotations

from pathlib import Path

from video_agent.adapters.jianying.import_package import ImportPackageError, _validate_supported_video_timeline
from video_agent.timeline import Timeline, TrackType


class DirectDraftError(RuntimeError):
    """表示旧版剪映明文草稿写入失败。"""


def _import_draft_lib():
    """延迟导入 pyJianYingDraft，未安装时抛出含安装指引的错误。

    返回:
        pyJianYingDraft 模块。

    异常:
        DirectDraftError: pyJianYingDraft 未安装时抛出。
    """
    try:
        import pyJianYingDraft as lib

        return lib
    except ImportError as exc:
        raise DirectDraftError(
            "pyJianYingDraft 未安装，无法写入旧版剪映草稿。"
            " 请运行: uv pip install 'video-agent[jianying-legacy]'"
        ) from exc


def _resolve_default_draft_root() -> Path:
    """返回剪映草稿根目录。"""
    import os

    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        raise DirectDraftError("无法获得 LOCALAPPDATA，不能定位剪映草稿目录")
    return Path(local) / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"


class DirectDraftWriter:
    """将统一时间线直接写入旧版（< 6.0.0）剪映明文草稿目录。"""

    def __init__(self, draft_root: Path | None = None):
        """初始化直写模式草稿写入器。

        参数:
            draft_root: 草稿根目录；None 时使用剪映真实目录（测试注入用）。
        """
        self._draft_root = draft_root

    def write(self, timeline: Timeline, project_name: str) -> Path:
        """将统一时间线写入剪映原生草稿目录。

        参数:
            timeline: 待写入的统一时间线。
            project_name: 目标草稿名称（不含路径字符）。

        返回:
            已创建的草稿目录路径。

        异常:
            DirectDraftError: pyJianYingDraft 未安装、草稿已存在或时间线不受支持时抛出。
            OSError: 草稿目录无法创建时抛出。
        """
        try:
            video_clips = _validate_supported_video_timeline(timeline)
        except ImportPackageError as exc:
            raise DirectDraftError(str(exc)) from exc

        lib = _import_draft_lib()

        root = self._draft_root if self._draft_root is not None else _resolve_default_draft_root()
        draft_path = root / project_name
        if draft_path.exists():
            raise DirectDraftError(f"草稿目录已存在: {draft_path}")

        draft_path.mkdir(parents=True)
        try:
            self._write_draft(timeline, video_clips, draft_path, lib)
        except DirectDraftError:
            raise
        except Exception as exc:
            raise DirectDraftError(f"pyJianYingDraft 写入失败: {exc}") from exc
        return draft_path

    def _write_draft(self, timeline, video_clips, draft_path, lib) -> None:
        """调用 pyJianYingDraft 构建草稿内容并写入目标目录。

        参数:
            timeline: 已校验的统一时间线。
            video_clips: 按时间顺序排列的视频片段列表。
            draft_path: 已创建的草稿目录路径。
            lib: pyJianYingDraft 模块。
        """
        # 时间单位：ms × 1000 = 微秒（剪映内部单位）
        script = lib.Script_file(
            timeline.canvas.width,
            timeline.canvas.height,
            int(timeline.canvas.fps),
        )

        for clip in video_clips:
            if clip.source is None or not clip.source.is_file():
                raise DirectDraftError(f"视频素材不存在: {clip.source}")
            segment = lib.Video_segment(
                str(clip.source),
                lib.Timerange(clip.source_start_ms * 1000, clip.duration_ms * 1000),
                target_timerange=lib.Timerange(clip.timeline_start_ms * 1000, clip.duration_ms * 1000),
            )
            script.add_segment(segment)

        for track in timeline.tracks:
            if track.type != TrackType.AUDIO:
                continue
            for clip in track.clips:
                if clip.source is None or not clip.source.is_file():
                    raise DirectDraftError(f"音频素材不存在: {clip.source}")
                segment = lib.Audio_segment(
                    str(clip.source),
                    lib.Timerange(clip.source_start_ms * 1000, clip.duration_ms * 1000),
                    target_timerange=lib.Timerange(clip.timeline_start_ms * 1000, clip.duration_ms * 1000),
                    volume=clip.volume,
                )
                script.add_segment(segment)

        for track in timeline.tracks:
            if track.type != TrackType.SUBTITLE:
                continue
            for clip in track.clips:
                segment = lib.Text_segment(
                    clip.text or "",
                    lib.Timerange(clip.timeline_start_ms * 1000, clip.duration_ms * 1000),
                )
                script.add_segment(segment)

        script.dumps(str(draft_path))
```

- [ ] **Step 4: 运行测试确认通过**

```
pytest tests/unit/test_jianying_direct_draft.py -v
```

预期：所有测试 PASS

- [ ] **Step 5: 提交**

```bash
git add src/video_agent/adapters/jianying/direct_draft.py tests/unit/test_jianying_direct_draft.py
git commit -m "feat: add DirectDraftWriter for pre-6.0.0 Jianying plaintext drafts"
```

---

### Task 4: 更新 `__init__.py` — 导出新符号和工厂函数

**Files:**
- Modify: `src/video_agent/adapters/jianying/__init__.py`

- [ ] **Step 1: 用新内容替换 `__init__.py`**

```python
# src/video_agent/adapters/jianying/__init__.py
from video_agent.adapters.jianying.capcut_cli import CapCutCliAdapter, JianyingExportError
from video_agent.adapters.jianying.direct_draft import DirectDraftError, DirectDraftWriter
from video_agent.adapters.jianying.import_package import ImportPackageError, prepare_import_package
from video_agent.adapters.jianying.task import JianyingTaskError, get_jianying_task_state, run_jianying_import_task
from video_agent.adapters.jianying.ui_automation import (
    JianyingAutomationError,
    add_jianying_subtitle_to_timeline,
    assemble_jianying_timeline,
    import_jianying_media,
    import_jianying_subtitle,
    inspect_jianying_windows,
    open_jianying_project,
)
from video_agent.adapters.jianying.version import JianyingVersionInfo, detect_jianying_version


def create_jianying_exporter(
    version_info: JianyingVersionInfo,
) -> DirectDraftWriter | None:
    """根据版本信息返回合适的剪映导出器。

    参数:
        version_info: detect_jianying_version() 返回的版本检测结果。

    返回:
        supports_direct_write 为 True 时返回 DirectDraftWriter，否则返回 None（走 UI 自动化路径）。
    """
    if version_info.supports_direct_write:
        return DirectDraftWriter()
    return None


__all__ = [
    "CapCutCliAdapter",
    "add_jianying_subtitle_to_timeline",
    "assemble_jianying_timeline",
    "create_jianying_exporter",
    "detect_jianying_version",
    "DirectDraftError",
    "DirectDraftWriter",
    "ImportPackageError",
    "JianyingAutomationError",
    "JianyingExportError",
    "JianyingTaskError",
    "JianyingVersionInfo",
    "get_jianying_task_state",
    "inspect_jianying_windows",
    "import_jianying_media",
    "import_jianying_subtitle",
    "open_jianying_project",
    "prepare_import_package",
    "run_jianying_import_task",
]
```

- [ ] **Step 2: 运行全部 jianying 单元测试确认不退化**

```
pytest tests/unit/test_jianying_adapter.py tests/unit/test_jianying_task.py tests/unit/test_jianying_direct_draft.py tests/unit/test_jianying_version.py -v
```

预期：所有测试 PASS

- [ ] **Step 3: 提交**

```bash
git add src/video_agent/adapters/jianying/__init__.py
git commit -m "feat: export new jianying symbols and create_jianying_exporter factory"
```

---

### Task 5: 更新 `jianying_tools.py` — 版本分支执行

**Files:**
- Modify: `src/video_agent/mcp/jianying_tools.py`
- Modify: `tests/unit/test_mcp_jianying.py`

- [ ] **Step 1: 编写新分支测试（在 `test_mcp_jianying.py` 末尾追加）**

```python
# 追加到 tests/unit/test_mcp_jianying.py 末尾

from video_agent.adapters.jianying.version import JianyingVersionInfo
from video_agent.adapters.jianying.direct_draft import DirectDraftWriter
from video_agent import mcp as mcp_pkg


def _legacy_version_info() -> JianyingVersionInfo:
    return JianyingVersionInfo(
        version=(5, 9, 0),
        encrypted_drafts=False,
        detection_method="executable",
        executable_path=None,
    )


def _modern_version_info() -> JianyingVersionInfo:
    return JianyingVersionInfo(
        version=(10, 7, 0),
        encrypted_drafts=True,
        detection_method="executable",
        executable_path=None,
    )


def test_export_jianying_uses_direct_write_for_legacy_version(tmp_path: Path, monkeypatch) -> None:
    """旧版剪映路径应返回 strategy=direct_write 且 confirmation_required=False。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, edit = _create_edit(tmp_path, monkeypatch)
    monkeypatch.setattr(jianying_tools, "detect_jianying_version", lambda: _legacy_version_info())

    fake_draft_path = Path(project["output_dir"]) / "fake-draft"
    fake_draft_path.mkdir()

    def _fake_write(self, timeline, project_name):
        return fake_draft_path

    monkeypatch.setattr(DirectDraftWriter, "write", _fake_write)

    task = jianying_tools.edit_export_jianying(edit["id"], "目标草稿")

    assert task["status"] == "completed"
    result = task["result"]
    assert result["strategy"] == "direct_write"
    assert result["confirmation_required"] is False
    assert result["jianying_version"] == "5.9.0"
    assert "next_cli_args" not in result


def test_export_jianying_uses_import_package_for_modern_version(tmp_path: Path, monkeypatch) -> None:
    """新版剪映路径应返回 strategy=import_package 且 confirmation_required=True。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, edit = _create_edit(tmp_path, monkeypatch)
    monkeypatch.setattr(jianying_tools, "detect_jianying_version", lambda: _modern_version_info())
    monkeypatch.setattr(jianying_tools, "prepare_import_package", _fake_prepare)

    task = jianying_tools.edit_export_jianying(edit["id"], "目标草稿")

    assert task["status"] == "completed"
    result = task["result"]
    assert result["strategy"] == "import_package"
    assert result["confirmation_required"] is True
    assert result["jianying_version"] == "10.7.0"
    assert result["next_cli_args"]


def test_export_jianying_uses_import_package_for_unknown_version(tmp_path: Path, monkeypatch) -> None:
    """版本未知时保守回退到 import_package 路径。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    project, edit = _create_edit(tmp_path, monkeypatch)
    unknown_info = JianyingVersionInfo(
        version=None, encrypted_drafts=True, detection_method="unknown", executable_path=None
    )
    monkeypatch.setattr(jianying_tools, "detect_jianying_version", lambda: unknown_info)
    monkeypatch.setattr(jianying_tools, "prepare_import_package", _fake_prepare)

    task = jianying_tools.edit_export_jianying(edit["id"], "目标草稿")

    assert task["status"] == "completed"
    assert task["result"]["strategy"] == "import_package"
    assert task["result"]["jianying_version"] is None
```

- [ ] **Step 2: 确认新测试失败**

```
pytest tests/unit/test_mcp_jianying.py -v -k "direct_write or modern_version or unknown_version"
```

预期：`AttributeError: module 'video_agent.mcp.jianying_tools' has no attribute 'detect_jianying_version'`

- [ ] **Step 3: 重写 `jianying_tools.py`**

```python
# src/video_agent/mcp/jianying_tools.py
from __future__ import annotations

from pathlib import Path

from video_agent.adapters.jianying import create_jianying_exporter, prepare_import_package
from video_agent.adapters.jianying.version import JianyingVersionInfo, detect_jianying_version
from video_agent.timeline import Timeline


def _validate_project_name(project_name: str) -> str:
    """校验并规范化用户确认的剪映目标草稿名称。

    参数:
        project_name: 用户准备导入内容的剪映目标草稿名称。

    返回:
        去除首尾空白后的目标草稿名称。

    异常:
        ValueError: 草稿名称为空或包含路径字符时抛出。
    """
    name = project_name.strip()
    if not name or name in {".", ".."} or "/" in name or "\\" in name or Path(name).name != name:
        raise ValueError("目标剪映草稿名不能为空或包含路径字符")
    return name


def _version_str(version_info: JianyingVersionInfo) -> str | None:
    """将版本元组格式化为字符串，无版本时返回 None。

    参数:
        version_info: 版本检测结果。

    返回:
        "major.minor.patch" 格式字符串或 None。
    """
    if version_info.version is None:
        return None
    return ".".join(str(v) for v in version_info.version)


def edit_export_jianying(edit_id: str, project_name: str) -> dict:
    """为已授权剪辑生成剪映导出结果，根据检测到的版本自动选择直写或导入包策略。

    参数:
        edit_id: 待导出的剪辑 ID。
        project_name: 用户准备导入内容的目标剪映草稿名称。

    返回:
        包含导出策略、路径、版本和确认信息的任务记录。

    异常:
        ValueError: 剪辑归属、素材引用或项目目录授权被篡改时抛出。
        OSError: 项目、剪辑或任务记录无法读写时抛出。
    """
    from video_agent.mcp import server

    edit, project = server._authorized_edit(edit_id)
    task = server._new_task("export_jianying", edit["project_id"], edit_id)
    output_dir = Path(project["output_dir"])
    try:
        name = _validate_project_name(project_name)
        version_info = detect_jianying_version()
        exporter = create_jianying_exporter(version_info)
        timeline = Timeline.model_validate(edit["timeline"])
        ver_str = _version_str(version_info)

        if exporter is not None:
            draft_path = exporter.write(timeline, name)
            draft_path = server._require_within(draft_path, output_dir, must_exist=True)
            result = {
                "strategy": "direct_write",
                "draft_path": str(draft_path),
                "project_name": name,
                "jianying_version": ver_str,
                "confirmation_required": False,
            }
        else:
            package = server._require_within(output_dir / f"{edit_id}-jianying", output_dir)
            prepared = prepare_import_package(timeline, package)
            prepared = server._require_within(Path(prepared), output_dir, must_exist=True)
            result = {
                "strategy": "import_package",
                "package": str(prepared),
                "project_name": name,
                "jianying_version": ver_str,
                "next_cli_args": [
                    "uv",
                    "run",
                    "video-agent",
                    "run-jianying-task",
                    str(prepared),
                    name,
                ],
                "confirmation_required": True,
                "confirmation": (
                    f"请先打开并确认目标剪映草稿"{name}"。后续 CLI 会清空该草稿当前时间线，"
                    "MCP 工具不会自动执行此操作。"
                ),
            }
        return server._finish_task(task, "completed", "剪映导出完成", result)
    except Exception as error:
        return server._finish_task(task, "failed", str(error))
```

- [ ] **Step 4: 运行全部 jianying MCP 测试**

```
pytest tests/unit/test_mcp_jianying.py -v
```

预期：所有测试 PASS（包括原有 4 个 + 新增 3 个）

- [ ] **Step 5: 提交**

```bash
git add src/video_agent/mcp/jianying_tools.py tests/unit/test_mcp_jianying.py
git commit -m "feat: branch jianying export by detected version in edit_export_jianying"
```

---

### Task 6: 更新 `diagnostics.py` — 新增版本字段

**Files:**
- Modify: `src/video_agent/diagnostics.py:88-93`
- Modify: `tests/unit/test_diagnostics.py`

- [ ] **Step 1: 编写失败测试（在 `test_diagnostics.py` 末尾追加）**

```python
# 追加到 tests/unit/test_diagnostics.py 末尾

from video_agent.adapters.jianying.version import JianyingVersionInfo
from video_agent import diagnostics as diagnostics_mod


def test_doctor_report_includes_jianying_version_fields(tmp_path, monkeypatch):
    """验证 doctor_report 在 jianying 部分包含版本检测字段。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    mock_info = JianyingVersionInfo(
        version=(10, 7, 0),
        encrypted_drafts=True,
        detection_method="executable",
        executable_path=None,
    )
    monkeypatch.setattr(diagnostics_mod, "detect_jianying_version", lambda: mock_info)

    report = doctor_report(data_dir=tmp_path / "data", config_path=tmp_path / "cfg.json")

    jianying = report["jianying"]
    assert jianying["version"] == "10.7.0"
    assert jianying["detection_method"] == "executable"
    assert jianying["encrypted_drafts"] is True
    assert jianying["export_strategy"] == "import_package"
    assert "direct_write_available" in jianying


def test_doctor_report_jianying_direct_write_strategy(tmp_path, monkeypatch):
    """旧版剪映检测结果应报告 direct_write 策略。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    mock_info = JianyingVersionInfo(
        version=(5, 9, 0),
        encrypted_drafts=False,
        detection_method="executable",
        executable_path=None,
    )
    monkeypatch.setattr(diagnostics_mod, "detect_jianying_version", lambda: mock_info)

    report = doctor_report(data_dir=tmp_path / "data", config_path=tmp_path / "cfg.json")

    assert report["jianying"]["export_strategy"] == "direct_write"
    assert report["jianying"]["version"] == "5.9.0"
```

- [ ] **Step 2: 确认新测试失败**

```
pytest tests/unit/test_diagnostics.py -v -k "jianying_version"
```

预期：`AssertionError: 'version' not in report['jianying']`

- [ ] **Step 3: 修改 `diagnostics.py`**

在 `diagnostics.py` 顶部 import 区追加：

```python
import sys
```

（`sys` 已经 import 了，所以无需追加）

在 `doctor_report` 函数中，替换 jianying 部分（当前第 89-93 行）：

```python
    # 在 doctor_report 函数内，替换现有 jianying 字典构建：
    jianying_section: dict[str, object] = {
        "platform_supported": sys.platform == "win32",
        "automation_available": importlib.util.find_spec("pywinauto") is not None,
        "direct_write_available": importlib.util.find_spec("pyJianYingDraft") is not None,
    }
    if sys.platform == "win32":
        from video_agent.adapters.jianying.version import detect_jianying_version

        version_info = detect_jianying_version()
        ver = ".".join(str(v) for v in version_info.version) if version_info.version else None
        jianying_section.update(
            {
                "version": ver,
                "detection_method": version_info.detection_method,
                "encrypted_drafts": version_info.encrypted_drafts,
                "export_strategy": "direct_write" if version_info.supports_direct_write else "import_package",
            }
        )
    else:
        jianying_section.update(
            {
                "version": None,
                "detection_method": None,
                "encrypted_drafts": None,
                "export_strategy": None,
            }
        )
```

完整替换后的 `doctor_report` 函数中的 jianying 部分，使 `report` dict 使用 `jianying_section`：

实际修改 `diagnostics.py` 的 `doctor_report` 函数，将这一段：
```python
        "jianying": {
            "platform_supported": sys.platform == "win32",
            "automation_available": importlib.util.find_spec("pywinauto") is not None,
        },
```

替换为：
```python
        "jianying": _build_jianying_section(),
```

并在 `doctor_report` 之前定义 `_build_jianying_section`：

```python
def _build_jianying_section() -> dict[str, object]:
    """构建剪映诊断信息，包含版本检测结果和导出策略。

    返回:
        含平台支持状态、版本信息和导出策略的剪映诊断字典。
    """
    section: dict[str, object] = {
        "platform_supported": sys.platform == "win32",
        "automation_available": importlib.util.find_spec("pywinauto") is not None,
        "direct_write_available": importlib.util.find_spec("pyJianYingDraft") is not None,
    }
    if sys.platform == "win32":
        from video_agent.adapters.jianying.version import detect_jianying_version

        version_info = detect_jianying_version()
        ver = ".".join(str(v) for v in version_info.version) if version_info.version else None
        section.update(
            {
                "version": ver,
                "detection_method": version_info.detection_method,
                "encrypted_drafts": version_info.encrypted_drafts,
                "export_strategy": "direct_write" if version_info.supports_direct_write else "import_package",
            }
        )
    else:
        section.update(
            {
                "version": None,
                "detection_method": None,
                "encrypted_drafts": None,
                "export_strategy": None,
            }
        )
    return section
```

- [ ] **Step 4: 运行全部 diagnostics 测试**

```
pytest tests/unit/test_diagnostics.py -v
```

预期：所有测试 PASS（包括原有 3 个 + 新增 2 个）

- [ ] **Step 5: 提交**

```bash
git add src/video_agent/diagnostics.py tests/unit/test_diagnostics.py
git commit -m "feat: add jianying version fields to doctor_report"
```

---

### Task 7: 更新 `pyproject.toml` — jianying-legacy 依赖和 pytest marker

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: 在 `[project.optional-dependencies]` 中新增 jianying-legacy 组**

在 `pyproject.toml` 的 `[project.optional-dependencies]` 区块末尾（`automation` 组之后）追加：

```toml
jianying-legacy = [
    "pyJianYingDraft>=0.1",
]
```

- [ ] **Step 2: 在 `[tool.pytest.ini_options]` 的 `markers` 列表末尾追加**

```toml
    "jianying_legacy: 必须显式授权才会写入真实旧版剪映草稿目录的端到端测试",
```

- [ ] **Step 3: 确认 pytest 识别新 marker**

```
pytest --co -q tests/unit/test_jianying_version.py 2>&1 | head -5
```

预期：无 `PytestUnknownMarkWarning` 告警

- [ ] **Step 4: 提交**

```bash
git add pyproject.toml
git commit -m "chore: add jianying-legacy optional dependency group and pytest marker"
```

---

### Task 8: 回归验证 — 全量单元测试

**Files:** 无新修改

- [ ] **Step 1: 运行全量单元测试**

```
pytest tests/unit/ -v
```

预期：所有测试 PASS，无 warning

- [ ] **Step 2: 确认 doctor CLI 包含新字段（不需要真实剪映）**

```
uv run video-agent doctor --json
```

预期：输出 JSON 包含 `jianying.version`、`jianying.detection_method`、`jianying.export_strategy`、`jianying.direct_write_available` 字段

- [ ] **Step 3: 最终提交（如有遗漏修改）**

```bash
git add -p
git commit -m "chore: final wiring and regression verification"
```

---

## 实现备注

1. **pyJianYingDraft API 验证**：`direct_draft.py` 中使用的 `Script_file`、`Video_segment`、`Audio_segment`、`Text_segment`、`Timerange`、`script.dumps()` 需要在安装真实库后对照 [GuanYixuan/pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) README 验证 API 签名，如有出入直接修正 `_write_draft` 方法即可，测试层不受影响。

2. **diagnostics.py 中 `detect_jianying_version` 的测试注入**：测试中使用 `monkeypatch.setattr(diagnostics_mod, "detect_jianying_version", ...)` 需要在 `diagnostics.py` 中确保 `detect_jianying_version` 在模块级别可被 patch（即通过 `from ... import detect_jianying_version` 在函数内部导入，或在 `_build_jianying_section` 中接受注入参数）。如 monkeypatch 不生效，改为在 `_build_jianying_section` 加 `detector` 参数并在 `test_diagnostics.py` 中直接调用 `_build_jianying_section(detector=lambda: mock_info)`。

3. **Task 5 中 `DirectDraftWriter.write` monkeypatch**：测试用 `monkeypatch.setattr(DirectDraftWriter, "write", _fake_write)` 需要 `DirectDraftWriter` 在 `jianying_tools` 的导入路径上可访问，由于 `jianying_tools.py` 通过 `create_jianying_exporter` 获取实例，monkeypatch 需打在类本身而非 `jianying_tools` 模块属性上，这正是当前测试的做法。
