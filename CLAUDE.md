# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

Video Agent 是一个面向中国大陆个人视频创作者的**本地优先**视频剪辑智能体，以 MCP 服务器形式对外暴露能力。它扫描并分析本地素材、从历史成片中学习创作者的剪辑风格、根据自然语言需求自动选材、用 FFmpeg 渲染预览，并导出可在剪映（CapCut）中继续精修的草稿。交互宿主是 Cherry Studio（或任意 MCP 客户端），领域核心与具体宿主解耦。

权威的产品规格、架构、里程碑和工具清单见 [docs/video-agent-mcp-product-plan.md](docs/video-agent-mcp-product-plan.md)。当前里程碑：M4（风格学习）已完成，M5（安全/试用基线）开发中。

## 仓库规范（AGENTS.md — 必读）

[AGENTS.md](AGENTS.md) 是所有改动必须遵守的约束。关键规则：

- **必须使用中文文档注释**：每个新增或修改的方法、函数和属性方法都要写中文 docstring，说明用途并逐项说明每个业务参数（`self`/`cls` 无需说明），有返回值时说明返回值，可能主动抛出异常时说明异常。对格式转换、兼容性处理、外部命令调用、关键校验和不直观算法补充简洁中文行内注释。编辑代码时保持现有的密集注释风格。
- **外部命令必须使用参数列表调用**，不拼接 Shell 命令字符串（如 `subprocess.run([ffmpeg, "-v", "error", ...])`）。
- 领域核心与 MCP、剪映、FFmpeg、模型供应商等外部实现保持解耦，外部实现统一封装在适配器后面。
- 优先使用标准库、现有依赖和已有抽象；不为尚未出现的需求提前增加抽象层。
- **每次改动都要补对应测试，并实际运行验证。**

## 常用命令

要求 Python ≥3.12。媒体/预览/导出相关工作需要 FFmpeg、FFprobe 在 PATH 中。

```powershell
# 安装（可编辑模式，含全部可选依赖组）— 推荐 uv，pip 同样可用
uv pip install -e ".[analysis,transcription,automation,dev]"
# 或: pip install -e ".[analysis,transcription,automation,dev]"

# 运行完整测试套件（pytest 配置在 pyproject.toml：testpaths=tests, pythonpath=src）
pytest

# 运行单个文件 / 单个测试
pytest tests/unit/test_analysis_mcp.py
pytest tests/unit/test_analysis_mcp.py::test_name -q

# 按层级运行
pytest tests/unit
pytest tests/integration   # 调用真实 FFmpeg/FFprobe；工具缺失时跳过
pytest tests/e2e           # 多数被环境变量门控（见下文）

# 环境 / 依赖检查
video-agent doctor          # 加 --json 输出机器可读格式
```

CLI 入口（定义于 `pyproject.toml`）：
- `video-agent` → `video_agent.cli:main`（Typer 开发 CLI：`doctor`、`validate-timeline`、`probe-media`、`render-preview`、`export-jianying`、`prepare-jianying`、`backup`/`restore`、`diagnostics collect`，以及各 `*-jianying-*`/`run-jianying-task` UI 自动化命令）。
- `video-agent-mcp` → `video_agent.mcp.server:main`（FastMCP stdio 服务器，核心交付物）。

### 危险 / 门控测试

真实剪映桌面端 E2E 测试（[tests/e2e/test_jianying_ui_opt_in.py](tests/e2e/test_jianying_ui_opt_in.py)，标记 `@pytest.mark.jianying_ui`）**会清空并覆盖当前打开草稿的时间线**。除非显式开启，否则跳过：
- `VIDEO_AGENT_RUN_JIANYING_UI_E2E=1`
- `VIDEO_AGENT_JIANYING_E2E_PROJECT=<你授权被清空覆盖的草稿名称>`

在未理解其会修改真实剪映状态的前提下，绝不要运行这些测试。

## 架构

### 统一时间线是核心契约

智能体绝不直接生成 FFmpeg 命令或剪映草稿 JSON。每个剪辑决策都先转换为经过校验的 `Timeline`（[src/video_agent/timeline/models.py](src/video_agent/timeline/models.py)），适配器只读消费它：

```
智能体剪辑决策 → 统一时间线 → FFmpeg 预览适配器
                          → 剪映草稿适配器
                          →（后续适配器）
```

`Timeline` 是严格的 Pydantic 模型（`extra="forbid"`），时间单位为**毫秒**，自带校验：轨道/片段 ID 全局唯一、同轨道内片段不重叠、每个片段必须有 `source` 或 `text`。适配器不得修改时间线；每次用户修订应生成新版本。改动剪辑/导出逻辑时通过模型校验，不要手工拼装草稿文件。

### `src/video_agent/` 下的分层结构

- `timeline/` — 统一时间线 Schema（跨层核心契约）。
- `projects/`、`media/`、`analysis/`、`styles/`、`editing/` — 领域核心，不依赖宿主/适配器。
  - `analysis/` — 素材分析（FFprobe 元数据、PySceneDetect 镜头切分并诚实回退到 whole-video、关键帧、可选 ASR、可选视觉分析）以及历史成片指标。
  - `editing/` — 确定性关键词 `search_segments` 和 `select_materials_with_fallback`（模型语义选材，不可用时诚实回退到关键词）。**目前没有**向量/语义检索 —— 不要把关键词匹配描述成语义检索。
  - `styles/` — 版本化风格画像 Schema、学习、应用（`apply_style_profile`）和修订。
- `models/` — `ModelGateway` 抽象；所有 LLM/视觉调用都经此（`from_env()` 配置），避免绑定单一供应商。
- `adapters/` — 封装在接口后的外部实现：
  - `ffmpeg/` — `render_preview`、`extract_keyframe`。
  - `jianying/` — 剪映集成。**剪映 10.7 草稿已加密**，直接写草稿会产生损坏工程。已验证的路径是"导入包 + 原生草稿 + UI 自动化"（`prepare_import_package` → 用户打开真实草稿 → `pywinauto` UI 自动化导入媒体/字幕并组装时间线）。任务可恢复，并带逐步骤结构化证据。剪映不暴露稳定的当前草稿标识，因此清空/覆盖时间线属于需要用户显式确认的高风险操作（CLI/任务要求用户传入 `project_name`）。
  - `models/` — `faster-whisper` 转录器、OpenAI 兼容视觉分析器。
- `mcp/` — `server.py` 是 FastMCP 服务器，注册约 18 个工具（`project_*`、`material_search`、`style_*`、`edit_*`、`task_*`）。它持有持久化辅助函数、异步任务管理，以及全部安全/授权校验。`jianying_tools.py` 包含 `edit_export_jianying`。
- `security/` — 路径授权（`validate_project_directories`、`_require_within`）、敏感信息脱敏、安全事件。
- `storage/sqlite.py` — `SQLiteRecordStore`，本地记录存储（支持从旧版 JSON 安全迁移并保留备份）。
- `config.py` — `TrialConfig`/`TrialMode`（offline / local_model / cloud_model），信任/权限模型。

### 安全与信任模型（普遍存在，并非可选）

这是 `mcp/server.py` 和规格 §15 的核心关切 —— 编辑时务必将其视为承重设计：

- **目录授权在项目创建时固化。** 项目存储 `materials_dir`/`output_dir`/`finished_videos_dir` 以及独立的授权记录；`_authorized_project` 在每次读取时交叉校验，被篡改即抛错。所有文件系统访问都经过 `_require_within(path, authorized_dir)`，它解析符号链接并拒绝越权。
- **记录带防篡改校验。** 风格版本、证据、历史成片指标在读取时重新推导稳定 ID 并重新校验，不一致即抛错，而非默认信任已存数据。风格版本不可变；修订生成新版本，由当前版本指针指向。
- **TrialConfig 门控对外模型调用。** `offline` 禁止任何网关；`local_model` 仅允许 localhost/回环地址；`cloud_model` 需要 `allow_cloud_model`；远程视觉分析额外需要项目级 `allow_remote_visual_analysis`。网关 URL 经结构化校验，内嵌凭据即拒绝。配置从 `VIDEO_AGENT_TRIAL_CONFIG` 加载，仅在该环境变量设置时才**强制执行**。
- **错误在持久化前脱敏。** 写入任务记录或报告的内容用 `_safe_error_message`（剥离已知 API key + 通用脱敏）—— 绝不持久化可能含密钥的原始异常文本。
- **长任务以异步任务运行**，而非内联，避免 MCP 调用阻塞。一个 4 工作线程的 `ThreadPoolExecutor` 执行任务；状态在 `_STATE_LOCK` 下存于 SQLite。服务重启时 `_recover_interrupted_tasks` 将在途任务收口为 `interrupted`/`cancelled`，且**绝不自动重放**。要尊重取消：`_finish_task` 即使在任务完成时也拒绝覆盖取消请求。

新增可能失败或未配置的能力时，遵循既有模式：发出明确的 `AnalysisCapabilityState`（available/unavailable/failed）并记录诚实的能力限制，而非静默降级。

## 配置（环境变量）

- `VIDEO_AGENT_DATA_DIR` — SQLite/数据目录（默认 `~/.video-agent`）。
- `VIDEO_AGENT_CONFIG` — 诊断使用的配置文件路径。
- `VIDEO_AGENT_TRIAL_CONFIG` — 信任/权限 JSON 路径；存在即开启强制执行。
- `VIDEO_AGENT_MODEL_BASE_URL` / `VIDEO_AGENT_MODEL_API_KEY` / `VIDEO_AGENT_MODEL` — 文本模型网关。
- `VIDEO_AGENT_VISION_BASE_URL` / `VIDEO_AGENT_VISION_API_KEY` / `VIDEO_AGENT_VISION_MODEL` — 视觉网关（与文本分离）。
- `VIDEO_AGENT_WHISPER_MODEL` / `VIDEO_AGENT_WHISPER_DEVICE` / `VIDEO_AGENT_WHISPER_COMPUTE_TYPE` — faster-whisper 转录。

Cherry Studio 宿主配置和完整的面向用户指南见 [docs/cherry-studio-mcp-setup.md](docs/cherry-studio-mcp-setup.md) 和 [docs/current-version-user-guide.md](docs/current-version-user-guide.md)。
