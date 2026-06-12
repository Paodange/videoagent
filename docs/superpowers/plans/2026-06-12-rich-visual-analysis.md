# 丰富视觉分析实现计划：多帧采样 + 结构化 Prompt

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每个镜头采样最多 3 帧（短镜头 1 帧、长镜头 3 帧），单次多图 API 调用，视觉模型返回结构化字段（景别/情绪/色调/运镜/场景），写入 MaterialLabel 供 material_search 检索。

**Architecture:** `sample_keyframe_positions` 负责采样策略；`VisualObservation` 扩展 5 个可选字段；`OpenAICompatibleVisualAnalyzer.analyze_keyframe` 新增 `list[bytes]` 多图输入路径；`server.py` 的分析循环依次调用三者，非中点临时帧在 `finally` 中清理。三个任务依赖关系：Task 1 和 Task 2 并行，Task 3 依赖两者。

**Tech Stack:** Python 3.12，Pydantic v2，urllib（标准库），pytest

---

## 文件结构

| 文件 | 变更类型 | 职责 |
|---|---|---|
| `src/video_agent/analysis/segments.py` | 修改 | 新增 `sample_keyframe_positions` 采样函数 |
| `src/video_agent/analysis/__init__.py` | 修改 | 导出 `sample_keyframe_positions` |
| `src/video_agent/analysis/interfaces.py` | 修改 | `VisualObservation` 新增 5 个可选字段；更新 Protocol 和 Unavailable 签名 |
| `src/video_agent/adapters/models/vision.py` | 修改 | `analyze_keyframe` 支持 `list[bytes]`；新结构化 Prompt |
| `src/video_agent/mcp/server.py` | 修改 | 分析循环改用多帧采样和结构化标签 |
| `tests/unit/test_analysis_segments.py` | 修改 | 新增 `sample_keyframe_positions` 测试 |
| `tests/unit/test_analysis_adapters.py` | 修改 | 新增多图和结构化字段测试 |
| `tests/unit/test_analysis_mcp.py` | 修改 | 更新 `_fake_extract`；新增结构化标签集成测试 |

---

## Task 1：`sample_keyframe_positions` 采样函数

**Files:**
- Modify: `src/video_agent/analysis/segments.py`
- Modify: `src/video_agent/analysis/__init__.py`
- Test: `tests/unit/test_analysis_segments.py`

- [ ] **Step 1：写失败测试**

在 `tests/unit/test_analysis_segments.py` 文件末尾追加：

```python
import pytest
from video_agent.analysis.segments import sample_keyframe_positions


def test_sample_short_shot_returns_single_midpoint() -> None:
    """验证时长小于 2000ms 的片段只返回中点一帧。"""
    assert sample_keyframe_positions(0, 1999) == [999]


def test_sample_exactly_2000ms_returns_three_frames() -> None:
    """验证时长恰好 2000ms 的片段返回 25/50/75 三帧。"""
    assert sample_keyframe_positions(0, 2000) == [500, 1000, 1500]


def test_sample_long_shot_returns_three_frames() -> None:
    """验证时长大于 2000ms 的片段返回 25/50/75 三帧。"""
    assert sample_keyframe_positions(0, 4000) == [1000, 2000, 3000]


def test_sample_non_zero_start_offsets_correctly() -> None:
    """验证非零起始时间的片段时间点被正确偏移。"""
    assert sample_keyframe_positions(1000, 5000) == [2000, 3000, 4000]


def test_sample_equal_boundaries_raise() -> None:
    """验证起止时间相等时抛出 ValueError。

    异常:
        ValueError: end_ms 不大于 start_ms 时抛出。
    """
    with pytest.raises(ValueError, match="end_ms"):
        sample_keyframe_positions(1000, 1000)


def test_sample_end_before_start_raises() -> None:
    """验证结束时间早于起始时间时抛出 ValueError。

    异常:
        ValueError: end_ms 不大于 start_ms 时抛出。
    """
    with pytest.raises(ValueError, match="end_ms"):
        sample_keyframe_positions(2000, 1000)
```

- [ ] **Step 2：运行测试，确认失败**

```powershell
pytest tests/unit/test_analysis_segments.py::test_sample_short_shot_returns_single_midpoint -v
```

期望：`FAILED` with `ImportError: cannot import name 'sample_keyframe_positions'`

- [ ] **Step 3：实现 `sample_keyframe_positions`**

在 `src/video_agent/analysis/segments.py` 文件末尾追加（`detect_video_segments` 函数之后）：

```python
def sample_keyframe_positions(start_ms: int, end_ms: int) -> list[int]:
    """按采样策略返回片段内关键帧抽取时间点列表。

    时长小于 2000ms 返回单个中点；否则返回 25%、50%、75% 三个时间点。

    参数:
        start_ms: 片段开始时间，单位为毫秒。
        end_ms: 片段结束时间，单位为毫秒。

    返回:
        片段内的关键帧时间点列表，元素为毫秒整数。

    异常:
        ValueError: end_ms 不大于 start_ms 时抛出。
    """
    if end_ms <= start_ms:
        raise ValueError("end_ms 必须大于 start_ms")
    duration = end_ms - start_ms
    if duration < 2000:
        return [start_ms + duration // 2]
    return [
        start_ms + duration // 4,
        start_ms + duration // 2,
        start_ms + 3 * duration // 4,
    ]
```

- [ ] **Step 4：在 `__init__.py` 中导出**

编辑 `src/video_agent/analysis/__init__.py`，将：

```python
from video_agent.analysis.segments import detect_video_segments, stable_segment_id
```

替换为：

```python
from video_agent.analysis.segments import (
    detect_video_segments,
    sample_keyframe_positions,
    stable_segment_id,
)
```

并在 `__all__` 列表中 `"detect_video_segments"` 后追加 `"sample_keyframe_positions"`：

```python
__all__ = [
    "AnalysisCapability",
    "AnalysisCapabilityState",
    "AnalysisReport",
    "CapabilityStatus",
    "LabelSource",
    "MaterialAnalysis",
    "MaterialAnalysisStatus",
    "MaterialLabel",
    "MaterialSegment",
    "SegmentKind",
    "detect_video_segments",
    "sample_keyframe_positions",
    "stable_segment_id",
]
```

- [ ] **Step 5：运行测试，确认全部通过**

```powershell
pytest tests/unit/test_analysis_segments.py -v
```

期望：所有测试 `PASSED`

- [ ] **Step 6：提交**

```powershell
git add src/video_agent/analysis/segments.py src/video_agent/analysis/__init__.py tests/unit/test_analysis_segments.py
git commit -m "feat: add sample_keyframe_positions for multi-frame shot sampling"
```

---

## Task 2：扩展 `VisualObservation` + 多图 `analyze_keyframe`

**Files:**
- Modify: `src/video_agent/analysis/interfaces.py`
- Modify: `src/video_agent/adapters/models/vision.py`
- Test: `tests/unit/test_analysis_adapters.py`

- [ ] **Step 1：写失败测试**

在 `tests/unit/test_analysis_adapters.py` 文件末尾追加：

```python
def test_visual_analyzer_sends_multi_image_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证多图输入构造包含多个 image_url 的用户消息并解析结构化字段。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    received: list[Request] = []
    content = json.dumps(
        {
            "summary": "人物站起来走向窗边",
            "tags": [],
            "confidence": 0.85,
            "shot_size": "medium",
            "emotion": "calm",
            "color_mood": "warm",
            "camera_movement": "static",
            "scene_type": "indoor",
        }
    )

    def fake_urlopen(request: Request, timeout: float):
        """模拟视觉模型 HTTP 调用并记录请求。

        参数:
            request: 适配器构造的 HTTP 请求。
            timeout: 请求超时时间。

        返回:
            假 OpenAI-compatible 响应。
        """
        received.append(request)
        return _FakeResponse(content)

    monkeypatch.setattr("video_agent.adapters.models.vision.urlopen", fake_urlopen)
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )

    result = analyzer.analyze_keyframe([b"frame1", b"frame2", b"frame3"])

    payload = json.loads(received[0].data)
    user_content = payload["messages"][1]["content"]
    image_items = [item for item in user_content if item.get("type") == "image_url"]
    assert len(image_items) == 3
    assert result.shot_size == "medium"
    assert result.emotion == "calm"
    assert result.camera_movement == "static"
    assert result.scene_type == "indoor"


def test_visual_analyzer_structured_fields_default_to_none_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证旧格式响应（无结构化字段）向后兼容，新字段默认为 None。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    content = json.dumps({"summary": "海边日落", "tags": [], "confidence": 0.9})
    monkeypatch.setattr(
        "video_agent.adapters.models.vision.urlopen",
        lambda r, timeout: _FakeResponse(content),
    )
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )

    result = analyzer.analyze_keyframe(b"frame")

    assert result.shot_size is None
    assert result.emotion is None
    assert result.color_mood is None
    assert result.camera_movement is None
    assert result.scene_type is None


def test_visual_analyzer_rejects_empty_frame_list() -> None:
    """验证空列表输入抛出明确的领域错误。"""
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )
    with pytest.raises(AnalysisAdapterError, match="不能为空"):
        analyzer.analyze_keyframe([])
```

- [ ] **Step 2：运行测试，确认失败**

```powershell
pytest tests/unit/test_analysis_adapters.py::test_visual_analyzer_sends_multi_image_request -v
```

期望：`FAILED` — `TypeError`（`analyze_keyframe` 不接受 `list`）

- [ ] **Step 3：在 `interfaces.py` 中扩展 `VisualObservation`**

编辑 `src/video_agent/analysis/interfaces.py`，将：

```python
class VisualObservation(BaseModel):
    """描述单张关键帧的标准化视觉观察结果。"""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    tags: list[VisualTag]
    confidence: float = Field(ge=0, le=1)
```

替换为：

```python
class VisualObservation(BaseModel):
    """描述关键帧（单张或多张）的标准化视觉观察结果。"""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    tags: list[VisualTag]
    confidence: float = Field(ge=0, le=1)
    shot_size: str | None = None        # close_up / medium / wide / aerial
    emotion: str | None = None          # happy / sad / tense / calm / neutral
    color_mood: str | None = None       # warm / cool / neutral / dark
    camera_movement: str | None = None  # static / zoom_in / zoom_out / pan / handheld
    scene_type: str | None = None       # indoor / outdoor / studio / nature
```

同时更新 `VisualAnalyzer` Protocol 和 `UnavailableVisualAnalyzer` 的 `analyze_keyframe` 签名，将：

```python
    def analyze_keyframe(
        self, keyframe: bytes | str, media_type: str = "image/jpeg"
    ) -> VisualObservation:
```

两处均改为：

```python
    def analyze_keyframe(
        self, keyframe: bytes | str | list[bytes], media_type: str = "image/jpeg"
    ) -> VisualObservation:
```

（`VisualAnalyzer` Protocol 里的 docstring 第一行改为：`"""分析关键帧字节、base64 字符串、data URL 或多图字节列表。"""`；`UnavailableVisualAnalyzer` 里的 docstring 第一行改为：`"""拒绝视觉分析请求并报告能力不可用。"""`，参数行新增 `keyframe: 调用方请求分析的图片输入。`）

- [ ] **Step 4：在 `vision.py` 中扩展 `analyze_keyframe`**

编辑 `src/video_agent/adapters/models/vision.py`，将整个 `analyze_keyframe` 方法替换为：

```python
    def analyze_keyframe(
        self,
        keyframe: bytes | str | list[bytes],
        media_type: str = "image/jpeg",
    ) -> VisualObservation:
        """发送单张或多张关键帧并严格解析结构化视觉观察结果。

        参数:
            keyframe: 图片原始字节、base64 字符串、图片 data URL，
                      或多张帧的字节列表（按时序排列）。
            media_type: 原始字节或裸 base64 字符串对应的图片 MIME 类型。

        返回:
            含摘要、标签、置信度及结构化属性的标准化视觉观察。

        异常:
            CapabilityUnavailableError: 网关未配置时抛出。
            AnalysisAdapterError: 输入无效、HTTP 调用或模型结果不符合协议时抛出。
        """
        if self._config is None:
            raise CapabilityUnavailableError("视觉分析能力未配置")
        if isinstance(keyframe, list):
            if not keyframe:
                raise AnalysisAdapterError("关键帧列表不能为空")
            if len(keyframe) == 1:
                return self.analyze_keyframe(keyframe[0], media_type)
            image_urls = [_image_data_url(f, media_type) for f in keyframe]
            user_content: list[dict] = [
                {"type": "text", "text": "按时序分析这组关键帧。"}
            ] + [
                {"type": "image_url", "image_url": {"url": url}}
                for url in image_urls
            ]
        else:
            image_url = _image_data_url(keyframe, media_type)
            user_content = [
                {"type": "text", "text": "分析这张关键帧。"},
                {"type": "image_url", "image_url": {"url": image_url}},
            ]
        payload = {
            "model": self._config.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "仅返回 JSON 对象，顶层只能包含以下字段："
                        "summary（字符串，描述画面内容或帧间变化）、"
                        "tags（列表，每项含 name/source/confidence）、"
                        "confidence（0 到 1）、"
                        "shot_size（close_up/medium/wide/aerial 之一，或 null）、"
                        "emotion（happy/sad/tense/calm/neutral 之一，或 null）、"
                        "color_mood（warm/cool/neutral/dark 之一，或 null）、"
                        "camera_movement（static/zoom_in/zoom_out/pan/handheld 之一，"
                        "单图时必须为 null）、"
                        "scene_type（indoor/outdoor/studio/nature 之一，或 null）。"
                        "不确定时返回 null。source 必须说明标签来源，"
                        "不得返回文件路径或其他字段。"
                    ),
                },
                {"role": "user", "content": user_content},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"
        request = Request(
            self._endpoint(),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._config.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
            result = json.loads(body["choices"][0]["message"]["content"])
            return VisualObservation.model_validate(result)
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise AnalysisAdapterError(f"视觉模型 HTTP 调用失败: {error}") from error
        except (
            UnicodeError,
            json.JSONDecodeError,
            KeyError,
            IndexError,
            TypeError,
            ValidationError,
        ) as error:
            raise AnalysisAdapterError("视觉模型响应不是符合协议的结构化 JSON") from error
```

- [ ] **Step 5：运行全部适配器测试，确认全部通过**

```powershell
pytest tests/unit/test_analysis_adapters.py -v
```

期望：所有测试 `PASSED`（包含 3 个新测试和全部原有测试）

- [ ] **Step 6：提交**

```powershell
git add src/video_agent/analysis/interfaces.py src/video_agent/adapters/models/vision.py tests/unit/test_analysis_adapters.py
git commit -m "feat: extend VisualObservation with structured fields and add multi-image support"
```

---

## Task 3：更新 `server.py` 分析循环

**Files:**
- Modify: `src/video_agent/mcp/server.py`
- Test: `tests/unit/test_analysis_mcp.py`

**前置条件：Task 1 和 Task 2 均已合入。**

- [ ] **Step 1：写失败测试**

在 `tests/unit/test_analysis_mcp.py` 文件末尾追加（注意文件顶部已有 `import json`，如无则添加）：

```python
def test_analyze_visual_structured_labels_written_to_segment(
    tmp_path: Path, monkeypatch
) -> None:
    """验证视觉分析结构化字段以 vision_structured 来源写入片段 labels。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    import json as _json

    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIDEO_AGENT_VISION_BASE_URL", "https://vision.invalid/v1")
    monkeypatch.setenv("VIDEO_AGENT_VISION_MODEL", "vision-model")
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)

    visual_json = _json.dumps(
        {
            "summary": "人物在室内对镜头微笑",
            "tags": [],
            "confidence": 0.9,
            "shot_size": "medium",
            "emotion": "happy",
            "color_mood": "warm",
            "camera_movement": None,
            "scene_type": "indoor",
        }
    )
    api_body = _json.dumps(
        {"choices": [{"message": {"content": visual_json}}]}
    ).encode()

    class _FakeResp:
        """模拟 urlopen 返回的上下文管理响应。"""

        def __enter__(self):
            """进入响应上下文。

            返回:
                当前假响应。
            """
            return self

        def __exit__(self, *args):
            """退出响应上下文。

            参数:
                args: 上下文管理器传入的异常信息。
            """

        def read(self) -> bytes:
            """读取假响应内容。

            返回:
                编码后的 OpenAI-compatible 响应。
            """
            return api_body

    monkeypatch.setattr(
        "video_agent.adapters.models.vision.urlopen",
        lambda req, timeout: _FakeResp(),
    )

    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])

    segment = server._list_records("material_segments")[0]
    label_names = {item["name"] for item in segment["labels"]}
    label_sources = {item["source"] for item in segment["labels"]}

    assert "shot_size:medium" in label_names
    assert "emotion:happy" in label_names
    assert "color_mood:warm" in label_names
    assert "scene_type:indoor" in label_names
    assert not any("camera_movement" in n for n in label_names)
    assert "vision_structured" in label_sources
```

- [ ] **Step 2：运行测试，确认失败**

```powershell
pytest tests/unit/test_analysis_mcp.py::test_analyze_visual_structured_labels_written_to_segment -v
```

期望：`FAILED` — 断言 `"shot_size:medium" in label_names` 失败（当前无结构化标签）

- [ ] **Step 3：在 `server.py` 中添加 `sample_keyframe_positions` 导入**

找到 `server.py` 中的：

```python
from video_agent.analysis import (
    AnalysisCapability,
    AnalysisCapabilityState,
    CapabilityStatus,
    ...
    detect_video_segments,
    stable_segment_id,
)
```

在 `detect_video_segments,` 后添加 `sample_keyframe_positions,`：

```python
from video_agent.analysis import (
    AnalysisCapability,
    AnalysisCapabilityState,
    CapabilityStatus,
    LabelSource,
    MaterialAnalysis,
    MaterialAnalysisStatus,
    MaterialLabel,
    MaterialSegment,
    SegmentKind,
    detect_video_segments,
    sample_keyframe_positions,
    stable_segment_id,
)
```

- [ ] **Step 4：替换 `server.py` 中的片段分析循环**

找到 `server.py` 中以下代码块（`visual_failures` 初始化到 `segment_ids.append` 之间）：

```python
                visual_failures: list[str] = []
                visual_unavailable_reason = None
                visual_successes = 0
                for segment_index, (start_ms, end_ms, kind) in enumerate(boundaries):
                    segment_id = stable_segment_id(
                        material_id, segment_index, start_ms, end_ms
                    )
                    keyframe = _require_within(
                        analysis_dir / material_id / f"{segment_id}.jpg", analysis_dir
                    )
                    visual_summary = None
                    visual_confidence = None
                    labels = []
                    try:
                        extracted = extract_keyframe(
                            source, (start_ms + end_ms) // 2, keyframe
                        )
                        keyframe_path = str(
                            _require_within(
                                Path(extracted), analysis_dir, must_exist=True
                            )
                        )
                        if (
                            visual_analyzer is not None
                            and visual_unavailable_reason is None
                        ):
                            try:
                                observation = visual_analyzer.analyze_keyframe(
                                    Path(keyframe_path).read_bytes()
                                )
                                visual_summary = observation.summary
                                visual_confidence = observation.confidence
                                labels = [
                                    {
                                        "name": tag.name,
                                        "source": tag.source,
                                        "confidence": tag.confidence,
                                    }
                                    for tag in observation.tags
                                ]
                                visual_successes += 1
                            except CapabilityUnavailableError as error:
                                visual_unavailable_reason = _safe_error_message(error)
                            except Exception as error:
                                visual_failures.append(
                                    f"{segment_id}: 视觉分析失败: "
                                    f"{_safe_error_message(error)}"
                                )
                    except Exception as error:
                        keyframe.unlink(missing_ok=True)
                        keyframe_path = None
                        keyframe_failures.append(
                            f"{segment_id}: {_safe_error_message(error)}"
                        )
```

整体替换为：

```python
                visual_failures: list[str] = []
                visual_unavailable_reason = None
                visual_successes = 0
                for segment_index, (start_ms, end_ms, kind) in enumerate(boundaries):
                    segment_id = stable_segment_id(
                        material_id, segment_index, start_ms, end_ms
                    )
                    keyframe = _require_within(
                        analysis_dir / material_id / f"{segment_id}.jpg", analysis_dir
                    )
                    visual_summary = None
                    visual_confidence = None
                    labels = []
                    keyframe_path: str | None = None
                    temp_frames: list[Path] = []
                    try:
                        positions = sample_keyframe_positions(start_ms, end_ms)
                        mid_index = len(positions) // 2
                        extracted_bytes: list[bytes] = []
                        for i, pos_ms in enumerate(positions):
                            if i == mid_index:
                                frame_path = keyframe
                            else:
                                frame_path = _require_within(
                                    analysis_dir
                                    / material_id
                                    / f"{segment_id}_frame{i}.jpg",
                                    analysis_dir,
                                )
                                temp_frames.append(frame_path)
                            ext = extract_keyframe(source, pos_ms, frame_path)
                            extracted_bytes.append(Path(ext).read_bytes())
                            if i == mid_index:
                                keyframe_path = str(
                                    _require_within(
                                        Path(ext), analysis_dir, must_exist=True
                                    )
                                )
                        if (
                            visual_analyzer is not None
                            and visual_unavailable_reason is None
                        ):
                            try:
                                frame_input = (
                                    extracted_bytes
                                    if len(extracted_bytes) > 1
                                    else extracted_bytes[0]
                                )
                                observation = visual_analyzer.analyze_keyframe(
                                    frame_input
                                )
                                visual_summary = observation.summary
                                visual_confidence = observation.confidence
                                labels = [
                                    {
                                        "name": tag.name,
                                        "source": tag.source,
                                        "confidence": tag.confidence,
                                    }
                                    for tag in observation.tags
                                ]
                                for field_name in (
                                    "shot_size",
                                    "emotion",
                                    "color_mood",
                                    "camera_movement",
                                    "scene_type",
                                ):
                                    value = getattr(observation, field_name, None)
                                    if value is not None:
                                        labels.append(
                                            {
                                                "name": f"{field_name}:{value}",
                                                "source": "vision_structured",
                                                "confidence": observation.confidence,
                                            }
                                        )
                                visual_successes += 1
                            except CapabilityUnavailableError as error:
                                visual_unavailable_reason = _safe_error_message(error)
                            except Exception as error:
                                visual_failures.append(
                                    f"{segment_id}: 视觉分析失败: "
                                    f"{_safe_error_message(error)}"
                                )
                    except Exception as error:
                        keyframe.unlink(missing_ok=True)
                        keyframe_path = None
                        keyframe_failures.append(
                            f"{segment_id}: {_safe_error_message(error)}"
                        )
                    finally:
                        for tmp in temp_frames:
                            tmp.unlink(missing_ok=True)
```

- [ ] **Step 5：更新 `_fake_extract` 去掉硬编码的时间点断言**

在 `tests/unit/test_analysis_mcp.py` 中找到：

```python
def _fake_extract(source: Path, at_ms: int, output: Path) -> Path:
    """模拟在片段中点成功抽取关键帧。

    参数:
        source: 被分析的视频路径。
        at_ms: 抽帧时间点，单位为毫秒。
        output: 关键帧输出路径。

    返回:
        已创建的关键帧输出路径。
    """
    assert at_ms == 1000
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"jpg")
    return output
```

替换为（去掉 `assert at_ms == 1000`，保留其余逻辑不变）：

```python
def _fake_extract(source: Path, at_ms: int, output: Path) -> Path:
    """模拟任意时间点抽取关键帧成功。

    参数:
        source: 被分析的视频路径。
        at_ms: 抽帧时间点，单位为毫秒。
        output: 关键帧输出路径。

    返回:
        已创建的关键帧输出路径。
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"jpg")
    return output
```

- [ ] **Step 6：运行全部 MCP 分析测试，确认全部通过**

```powershell
pytest tests/unit/test_analysis_mcp.py -v
```

期望：所有测试 `PASSED`（包含新测试和全部原有测试）

- [ ] **Step 7：运行全量测试，确认无回归**

```powershell
pytest tests/unit -v
```

期望：所有测试 `PASSED`（允许 1 个已知 FFmpeg 路径失败）

- [ ] **Step 8：提交**

```powershell
git add src/video_agent/mcp/server.py tests/unit/test_analysis_mcp.py
git commit -m "feat: multi-frame keyframe sampling and structured visual labels in analysis pipeline"
```
