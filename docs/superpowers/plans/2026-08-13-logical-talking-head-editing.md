# 普通话口播逻辑混剪实现计划

> 日期：2026-08-13
> 依赖设计：`docs/superpowers/specs/2026-08-13-logical-talking-head-editing-design.md`

## 目标

在保持现有传统粗剪兼容性的前提下，新增完整句保护、候选去重、叙事规划、连贯性复核、字幕重映射和剪映 10.7 可编辑导入闭环。每个任务必须先补测试，测试通过后单独本地提交。

## 任务拆分

当前进度：Task 1 至 Task 5 已完成自动化实现与本地提交；Task 6 的自动化回归已完成，真实剪映 10.7 桌面验收待明确授权和真实口播素材。

### Task 1：完整句领域模型与候选构建

涉及文件：

- 新增 `src/video_agent/editing/speech.py`
- 修改 `src/video_agent/editing/__init__.py`
- 新增 `tests/unit/test_speech_editing.py`

交付内容：

- `SpeechSentence`、`SpeechPassage`。
- 稳定 ID、文本规范化、上下文依赖检测。
- 从可信转录跨度构建完整句。
- 单句与相邻自然段候选。
- 目标时长只能在完整句边界截取。

提交前测试：

```powershell
uv run --extra dev pytest tests/unit/test_speech_editing.py -q
```

### Task 2：确定性去重与叙事计划

涉及文件：

- 新增 `src/video_agent/editing/narrative.py`
- 修改 `src/video_agent/editing/__init__.py`
- 新增 `tests/unit/test_narrative_editing.py`

交付内容：

- `NarrativeSlot`、`LogicalEditPlan`。
- 完全重复、规范化重复和高词项重合检测。
- 默认口播叙事槽位。
- 无模型时可解释的确定性规划。
- 上下文依赖、重复组和必要槽位复核。

提交前测试：

```powershell
uv run --extra dev pytest tests/unit/test_narrative_editing.py -q
```

### Task 3：严格结构化模型规划协议

涉及文件：

- 修改 `src/video_agent/models/gateway.py`
- 修改 `src/video_agent/editing/narrative.py`
- 修改 `tests/unit/test_model_gateway.py`
- 修改 `tests/unit/test_narrative_editing.py`

交付内容：

- 模型只接收稳定候选 ID、原文、时长与安全元数据。
- 模型只返回槽位、候选 ID、理由和补拍建议。
- 拒绝未知 ID、重复 ID、新台词、非法槽位和不合法顺序。
- 模型失败时回退确定性计划并记录原因。

提交前测试：

```powershell
uv run --extra dev pytest tests/unit/test_model_gateway.py tests/unit/test_narrative_editing.py -q
```

### Task 4：逻辑粗剪 MCP 闭环

涉及文件：

- 修改 `src/video_agent/mcp/server.py`
- 修改 `src/video_agent/analysis/models.py` 或新增独立转录记录类型
- 修改 `tests/unit/test_mcp_server.py`
- 修改 `tests/unit/test_analysis_mcp.py`

交付内容：

- 持久化素材级标准化转录跨度。
- 新增逻辑口播剪辑入口，传统 `edit_create` 保持兼容。
- 输出视频轨、字幕轨、逻辑计划和选择证据。
- 没有可靠转录时诚实拒绝或显式降级。

提交前测试：

```powershell
uv run --extra dev pytest tests/unit/test_mcp_server.py tests/unit/test_analysis_mcp.py -q
```

### Task 5：独立原声与字幕导入包

涉及文件：

- 修改 `src/video_agent/adapters/jianying/import_package.py`
- 修改 `src/video_agent/adapters/jianying/task.py`
- 必要时修改 `src/video_agent/adapters/jianying/ui_automation.py`
- 修改 `tests/integration/test_jianying_import_package.py`
- 修改 `tests/unit/test_jianying_task.py`

交付内容：

- 每个视频候选对应一个独立原声音频文件。
- 清单保存视频与音频的一一对应关系。
- SRT 使用最终时间线字幕轨。
- UI 自动化按确定性顺序导入和放置。
- 无法自动链接时明确返回限制。

提交前测试：

```powershell
uv run --extra dev pytest tests/integration/test_jianying_import_package.py tests/unit/test_jianying_task.py -q
```

### Task 6：完整回归与真实剪映验收

自动化测试：

```powershell
uv run --extra dev --extra analysis --extra transcription --extra automation pytest -q
```

真实验收需要用户提供或授权：

- 至少 5 组有人工听写的普通话单人口播素材。
- 剪映专业版 10.7.x 测试草稿。
- 明确允许执行真实桌面 UI 自动化。

验收结束后记录版本、窗口尺寸、显示缩放、成功步骤和已知限制，并创建最终本地提交。

## 提交纪律

每个 Task 遵循：

1. 检查工作区只包含本 Task 改动。
2. 运行该 Task 指定测试。
3. 运行 `git diff --check`。
4. 使用中文提交信息创建本地提交。
5. 提交后确认 `git status --short` 为空，再进入下一 Task。
