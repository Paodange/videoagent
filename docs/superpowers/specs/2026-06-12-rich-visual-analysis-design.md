# 丰富视觉分析设计：多帧采样 + 结构化 Prompt

> 日期：2026-06-12
> 状态：待实现

## 背景

当前每个镜头片段只抽取中点一帧发给视觉模型，Prompt 仅要求返回 `summary / tags / confidence`，无法捕捉动态内容（运镜、动作弧）和结构化视觉属性（景别、情绪、色调）。本设计通过多帧采样和结构化 Prompt 提升分析质量，同时保持现有数据模型和向后兼容性。

## 版本阈值

| 镜头时长 | 采样帧数 | 采样位置 |
|---|---|---|
| < 2000ms | 1 帧 | 50%（现有行为） |
| >= 2000ms | 3 帧 | 25% / 50% / 75% |

## 架构

### 修改文件

- `src/video_agent/analysis/segments.py` — 新增 `sample_keyframe_positions()`
- `src/video_agent/adapters/models/vision.py` — 扩展 `VisualObservation`，支持多图请求，丰富 Prompt
- `src/video_agent/mcp/server.py` — 多帧抽取、传入 `analyze_keyframe`，分析后删除非中点帧

### 不改动

- `MaterialSegment` schema — `keyframe_path` 继续存 50% 帧路径，新增字段以 `MaterialLabel` 形式存入现有 `labels[]`
- `material_search` — 无需修改，结构化标签自动参与关键词匹配
- 其余适配器、CLI、测试基础设施

### 数据流

```
project_analyze_materials（server.py）
    │
    ├─ detect_video_segments()                    [现有]
    │
    └─ 每个片段：
        ├─ sample_keyframe_positions(start, end)  [新增] → [pos_ms, ...]
        ├─ extract_keyframe(source, pos_ms, ...)  [现有，循环调用]
        │       保留 50% 帧路径作为 keyframe_path
        │       其余帧为临时文件
        ├─ analyze_keyframe([frame_bytes, ...])   [扩展，支持多图]
        │       单次 API 调用，多图消息
        │       返回 VisualObservation（含结构化字段）
        ├─ 写入 MaterialSegment.visual_summary
        ├─ 写入 MaterialSegment.visual_confidence
        ├─ 写入 MaterialSegment.labels（含结构化标签）
        └─ 删除非中点临时帧文件
```

## 模块接口

### `segments.py` 新增函数

```python
def sample_keyframe_positions(start_ms: int, end_ms: int) -> list[int]:
    """按采样策略返回片段内关键帧抽取时间点列表。

    参数:
        start_ms: 片段开始时间，单位毫秒。
        end_ms: 片段结束时间，单位毫秒。

    返回:
        时长 < 2000ms 时返回 [mid]；否则返回 [25%, 50%, 75%] 三个时间点。

    异常:
        ValueError: end_ms <= start_ms 时抛出。
    """
```

### `vision.py` 扩展

**`VisualObservation` 新增可选字段：**

```python
class VisualObservation(BaseModel):
    summary: str                        # 跨帧叙述性描述（多帧时描述变化）
    tags: list[VisualTag]               # 自由标签（现有）
    confidence: float
    shot_size: str | None = None        # close_up / medium / wide / aerial
    emotion: str | None = None          # happy / sad / tense / calm / neutral
    color_mood: str | None = None       # warm / cool / neutral / dark
    camera_movement: str | None = None  # static / zoom_in / zoom_out / pan / handheld
    scene_type: str | None = None       # indoor / outdoor / studio / nature
```

旧模型（不返回结构化字段）自然填 `None`，向后兼容。

**`analyze_keyframe` 扩展为接受多图：**

```python
def analyze_keyframe(
    self,
    keyframe: bytes | str | list[bytes],  # 新增 list[bytes] 多图输入
    media_type: str = "image/jpeg",
) -> VisualObservation:
```

- 单图输入（`bytes | str`）行为不变
- 多图输入（`list[bytes]`）构造多图消息，要求模型描述帧间变化

**多图 Prompt：**

```
System:
仅返回 JSON 对象，顶层只能包含以下字段：
summary（字符串，描述这组帧之间发生了什么）、
tags（列表，每项含 name/source/confidence）、
confidence（0-1）、
shot_size（close_up/medium/wide/aerial/null）、
emotion（happy/sad/tense/calm/neutral/null）、
color_mood（warm/cool/neutral/dark/null）、
camera_movement（static/zoom_in/zoom_out/pan/handheld/null）、
scene_type（indoor/outdoor/studio/nature/null）。
不确定的字段返回 null。不得返回其他字段。

User:
[图1] [图2] [图3]
"按时序分析这组关键帧。"
```

单图和多图均使用新 Prompt；区别在于消息中放一张还是三张图。单图时 `camera_movement` 字段模型应返回 `null`（无法判断运镜方向）。

### `server.py` 修改

`project_analyze_materials` 中的片段分析循环：

1. 调用 `sample_keyframe_positions(start_ms, end_ms)` 得到位置列表
2. 循环调用 `extract_keyframe` 抽取所有帧，中点帧写 `keyframe_path`，其余帧写临时路径
3. 读取所有帧字节，传给 `visual_analyzer.analyze_keyframe(list[bytes])`
4. 从 `VisualObservation` 读取结构化字段，追加为 `MaterialLabel`（`source="vision_structured"`）
5. `finally` 块中删除非中点临时帧文件

**结构化字段 → `MaterialLabel` 映射：**

| 字段 | label name | source |
|---|---|---|
| `shot_size` | `"shot_size:{value}"` | `"vision_structured"` |
| `emotion` | `"emotion:{value}"` | `"vision_structured"` |
| `color_mood` | `"color_mood:{value}"` | `"vision_structured"` |
| `camera_movement` | `"camera_movement:{value}"` | `"vision_structured"` |
| `scene_type` | `"scene_type:{value}"` | `"vision_structured"` |

示例：`MaterialLabel(name="emotion:happy", source="vision_structured", confidence=0.92)`

`None` 值的字段不写入 `labels`。

## 向后兼容性

- 现有 `MaterialSegment` 记录不受影响；`labels` 只是多了几条，检索仍按关键词匹配
- 未配置视觉分析器时，整个流程跳过，行为与现在完全相同
- 仅有单图的现有测试无需修改

## 测试策略

### 新增测试

**`tests/unit/test_analysis_segments.py`（新增）**

| 场景 | 验证点 |
|---|---|
| 时长 < 2000ms | 返回 `[mid]` 单帧 |
| 时长 = 2000ms | 返回 3 帧 |
| 时长 > 2000ms | 返回 `[25%, 50%, 75%]` |
| start >= end | 抛 `ValueError` |

**`tests/unit/test_vision_analyzer.py`（新增测试用例）**

| 场景 | 验证点 |
|---|---|
| 单图输入 | 行为与现有一致 |
| 多图输入 `list[bytes]` | 构造多图消息，解析含结构化字段的响应 |
| 模型不返回结构化字段 | `shot_size` 等均为 `None`，不报错 |
| 空列表输入 | 抛 `AnalysisAdapterError` |

### 修改已有测试

- `tests/unit/test_analysis_mcp.py`：mock `analyze_keyframe` 返回含结构化字段的 `VisualObservation`，验证 `labels` 包含 `vision_structured` 条目
