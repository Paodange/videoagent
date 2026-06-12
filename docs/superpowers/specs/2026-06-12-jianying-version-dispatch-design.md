# 剪映版本分发设计

> 日期：2026-06-12  
> 状态：待实现

## 背景

当前剪映导出唯一路径为 UI 自动化（pywinauto），要求用户保持剪映前台打开且不锁屏。  
剪映从 **6.0.0 开始对草稿文件加密**，6.0.0 以下版本草稿为明文 JSON，可直接写入。  
本设计让系统自动检测剪映版本，旧版走直写路径，新版走现有 UI 自动化路径。

## 版本阈值

| 剪映版本 | 草稿状态 | 导出策略 |
|---|---|---|
| < 6.0.0 | 明文 JSON | `direct_write`：pyJianYingDraft 直接写入 |
| >= 6.0.0 | 已加密 | `import_package`：现有导入包 + UI 自动化 |
| 无法检测 | 未知 | `import_package`（保守回退） |

## 架构

### 新增文件

- `src/video_agent/adapters/jianying/version.py` — 版本检测
- `src/video_agent/adapters/jianying/direct_draft.py` — pyJianYingDraft 封装

### 修改文件

- `src/video_agent/adapters/jianying/__init__.py` — 导出新符号，新增工厂函数
- `src/video_agent/mcp/jianying_tools.py` — 调用工厂，分支写入 result
- `src/video_agent/diagnostics.py` — doctor_report 新增版本字段
- `pyproject.toml` — 新增 `jianying-legacy` 可选依赖组

### 数据流

```
edit_export_jianying（MCP 工具）
    │
    ├─ _authorized_edit()                        [现有]
    ├─ detect_jianying_version()                 [新增]
    │       ├─ 读取 JianyingPro.exe 文件版本（ctypes）
    │       └─ 兜底：检查已有草稿 draft_content.json 首字节
    │
    ├─ create_jianying_exporter(version_info)    [新增工厂]
    │       ├─ version < (6,0,0)  → DirectDraftWriter
    │       └─ version >= (6,0,0) 或未知 → None（走现有路径）
    │
    └─ 分支执行
            ├─ DirectDraftWriter.write()         直接完成，confirmation_required=False
            └─ prepare_import_package()          生成包，confirmation_required=True
```

## 模块接口

### `version.py`

```python
@dataclass(frozen=True)
class JianyingVersionInfo:
    version: tuple[int, int, int] | None  # None 表示无法读取
    encrypted_drafts: bool                # True = 草稿加密
    detection_method: str                 # "executable" | "draft_content" | "unknown"
    executable_path: Path | None

    @property
    def supports_direct_write(self) -> bool:
        return not self.encrypted_drafts


def detect_jianying_version(
    *,
    executable_path: Path | None = None,  # 测试注入
    draft_root: Path | None = None,        # 测试注入
) -> JianyingVersionInfo:
    """检测本机剪映版本和草稿加密状态。所有异常内部捕获，从不向外抛出。"""
```

检测逻辑：
1. 定位 `%LOCALAPPDATA%\JianyingPro\JianyingPro.exe`，用 ctypes 读取 Windows 文件版本
2. 读取失败时扫描 `%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft\` 下任意 `draft_content.json`，检查首字节是否为 `{`
3. 两步均失败返回 `method="unknown"`、`encrypted_drafts=True`

`_draft_project_path()` 从 `task.py` 提升为公开函数并移入 `version.py`，供两处共用。

### `direct_draft.py`

```python
class DirectDraftError(RuntimeError):
    """表示旧版剪映明文草稿写入失败。"""


class DirectDraftWriter:
    def __init__(self, draft_root: Path | None = None):
        """参数:
            draft_root: 草稿根目录；None 时使用剪映真实目录（测试注入用）。
        """

    def write(self, timeline: Timeline, project_name: str) -> Path:
        """将统一时间线写入剪映原生草稿目录。

        异常:
            DirectDraftError: pyJianYingDraft 未安装、草稿已存在、
                              时间线结构不受支持时抛出。
            OSError: 草稿目录无法创建时抛出。
        """
```

Timeline → pyJianYingDraft 映射：

| 统一时间线字段 | pyJianYingDraft 调用 |
|---|---|
| `Canvas(width, height, fps)` | 脚本画布参数 |
| `VIDEO` 轨道 `Clip` | `VideoSegment`，时间单位 ms × 1000 |
| `AUDIO` 轨道 `Clip` | `AudioSegment(volume=clip.volume)` |
| `SUBTITLE` 轨道 `Clip` | `TextSegment(text, start, duration)` |

限制（与 `prepare_import_package` 一致）：
- 仅支持单条视频轨，片段必须连续无空隙
- 不支持转场、特效、关键帧动画
- 校验复用 `_validate_supported_video_timeline()`

pyJianYingDraft 延迟导入：调用时才 import，未安装抛带安装指引的 `DirectDraftError`。

### `adapters/jianying/__init__.py` 工厂

```python
def create_jianying_exporter(
    version_info: JianyingVersionInfo,
) -> DirectDraftWriter | None:
    """supports_direct_write 为 True 时返回 DirectDraftWriter，否则返回 None。"""
    if version_info.supports_direct_write:
        return DirectDraftWriter()
    return None
```

### `jianying_tools.py` 返回结构

旧版路径（直写）：
```json
{
  "strategy": "direct_write",
  "draft_path": "C:/Users/.../JianyingPro/.../my-draft",
  "project_name": "my-draft",
  "jianying_version": "5.9.0",
  "confirmation_required": false
}
```

新版路径（导入包，现有逻辑）：
```json
{
  "strategy": "import_package",
  "package": "C:/output/edit-xxx-jianying",
  "project_name": "my-draft",
  "jianying_version": "10.7.0",
  "next_cli_args": ["uv", "run", "video-agent", "run-jianying-task", "..."],
  "confirmation_required": true,
  "confirmation": "请先打开并确认目标剪映草稿..."
}
```

### `diagnostics.py` 新增字段

```python
"jianying": {
    "platform_supported": True,
    "version": "10.7.0",           # 或 None
    "detection_method": "executable",  # "executable"|"draft_content"|"unknown"
    "encrypted_drafts": True,
    "export_strategy": "import_package",  # "import_package"|"direct_write"|"unknown"
    "automation_available": True,
    "direct_write_available": False,   # pyJianYingDraft 是否已安装
}
```

非 Windows 平台跳过版本检测，`version`/`detection_method`/`encrypted_drafts`/`export_strategy` 均为 `None`。

## 依赖

```toml
[project.optional-dependencies]
jianying-legacy = [
    "pyJianYingDraft>=0.1",  # 版本号安装前确认；备选 git+https://github.com/GuanYixuan/pyJianYingDraft
]
```

## 测试策略

### 新增测试文件

**`tests/unit/test_jianying_version.py`**

| 场景 | 方式 |
|---|---|
| exe 版本 < 6.0.0 | 注入 tmp_path 伪造文件 + mock ctypes |
| exe 版本 >= 6.0.0 | 同上 |
| exe 不存在，草稿首字节 `{` | tmp_path 建假草稿 |
| exe 不存在，草稿首字节非 `{` | 同上 |
| 两步均失败 | 空目录注入 |
| 非 Windows | `monkeypatch` sys.platform |

**`tests/unit/test_jianying_direct_draft.py`**

| 场景 | 方式 |
|---|---|
| 正常时间线 → 草稿目录创建、JSON 合法 | `DirectDraftWriter(draft_root=tmp_path)` + mock pyJianYingDraft |
| 草稿已存在 → `DirectDraftError` | tmp_path 预建同名目录 |
| pyJianYingDraft 未安装 → 带指引的 `DirectDraftError` | monkeypatch import 失败 |
| 多视频轨 → `DirectDraftError` | 违规 Timeline |
| 视频片段有空隙 → `DirectDraftError` | 同上 |

### 修改已有测试文件

- `tests/unit/test_diagnostics.py`：新增 jianying 字段断言
- `tests/unit/test_jianying_tools.py`：mock `detect_jianying_version()`，验证两条分支的 result 结构

### E2E 测试（暂不实现，预留）

```python
@pytest.mark.jianying_legacy
@pytest.mark.skipif(
    os.environ.get("VIDEO_AGENT_RUN_LEGACY_JIANYING_E2E") != "1",
    reason="需要显式设置才会写入真实旧版剪映草稿",
)
def test_direct_draft_writes_valid_jianying_project(...): ...
```

## 未来扩展

加密逆向成功后，只需：
1. 新增 `encrypted_draft.py`（第三策略）
2. 工厂函数加一个 `elif version_info.version >= (6, 0, 0) and decryption_key_known`
3. 统一时间线和 MCP 工具层零改动
