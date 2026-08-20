# Video Agent 落地执行手册

> 当前状态：M4 个人风格学习已完成；M5 已提供首版 Windows 安装包和首次配置向导。

## 当前已完成

- Python 项目与隔离环境配置
- 统一时间线最小模型
- 时间线 ID、时长和轨道重叠校验
- FFmpeg、FFprobe 环境检测命令
- Media Probe 与真实媒体集成测试
- 单视频轨连续片段 FFmpeg 预览渲染
- 示例时间线与基础单元测试
- 剪映 10.7 原生草稿导入包与 UI 自动化组装验证
- 可恢复剪映任务、目标草稿绑定、内容指纹和任务锁
- 当前 17 个 MCP 工具及 stdio 协议级验收
- MCP 项目授权固化、路径越权防护及对应测试
- Cherry Studio Windows stdio 配置与首次验收指南
- 镜头切分、诚实的 whole-video fallback、关键帧和片段标签
- 可选 faster-whisper 转录与可选视觉模型分析
- `material_search` 本地确定性关键词片段检索与片段边界 `edit_create`
- 素材分析报告
- 风格画像 Schema、证据可信度、版本化学习/查看/列表/修订
- 历史成片目录授权、确定性分析和报告 MCP
- `edit_create(style_id/style_version)` 应用画幅、目标时长、镜头节奏和开场节奏
- `edit_revise` 受控删除、调序、裁剪和可信片段替换，并保留原剪辑
- `edit_create_logical` 完整句保护、确定性去重、叙事规划、字幕映射和素材不足提示

验证命令：

```powershell
uv sync --extra dev
uv run pytest -q
uv run video-agent doctor
uv run video-agent validate-timeline examples/timeline.minimal.json
```

## 落地原则

先证明确定性的底层链路，再开发 Agent 和多模态分析：

```text
统一时间线
  -> FFmpeg 预览
  -> 剪映草稿
  -> MCP 工具
  -> 素材理解
  -> 风格学习
```

如果预览和剪映草稿不能从同一时间线稳定生成，后续 Agent 能力没有可靠落点。

## M1 执行清单

### 1. 准备测试环境与素材

- 安装当前目标版本的剪映专业版。
- 在剪映中人工创建一个最小基准草稿。
- 基准草稿包含两个视频片段、一条音频和一条字幕。
- 准备两个 5 至 10 秒的无版权测试视频和一段测试音频。
- 记录剪映版本、草稿目录和草稿文件结构。

### 2. 实现 Media Probe（已完成）

输入媒体路径，调用 FFprobe 输出结构化元数据：

- 时长
- 视频与音频流
- 宽高、帧率和编码
- 音频采样率和声道
- 文件可访问性

验收：无效文件返回结构化错误，有效媒体结果可持久化。

### 3. 实现 FFmpeg Preview Adapter（已完成）

第一版仅支持：

- [x] 视频片段裁剪
- [x] 视频片段顺序拼接
- [x] 统一缩放与画布适配
- [x] 背景音频
- [x] 基础字幕

验收：从 `examples/timeline.minimal.json` 和真实测试素材生成 `preview.mp4`。

### 4. 验证剪映草稿方案

分别评估 CapCutAPI、CapCut Mate 或其他候选实现：

- 是否支持当前剪映版本
- 是否能写入视频、音频和字幕
- 是否能准确表达素材裁剪区间
- 是否需要读取或修改加密内容
- 开源许可证是否允许当前使用方式
- 项目是否持续维护

所有第三方能力必须封装在 `JianyingAdapter` 后面。

验收：从统一时间线生成草稿，并由剪映正常打开和继续编辑。

当前进展：

- 已选择 `capcut-cli` 作为第一版 Adapter 验证入口。
- 已验证创建草稿、添加视频、音频、文字和执行结构检查。
- 已发现并验证 Windows 绝对素材路径问题及相对路径规避方案。
- 已实现第一版 `CapCutCliAdapter` 和 `export-jianying` CLI 命令。
- 已处理 Windows `npx.cmd` 启动兼容问题。
- 尚需安装剪映并完成真实打开验证。
- 已检测剪映专业版 10.7.0.14095，并生成 `M1-Video-Agent-Validation` 测试草稿。
- 自动结构验证已通过，等待剪映内打开、编辑和导出验收。
- 验收记录见 `docs/m1-validation-report.md`。
- 剪映 10.7 草稿加密后，已切换到“导入包 + UI 自动化”路线。
- 已验证自动导入媒体、导入 SRT、清空时间线、添加底片和背景音频。
- 已验证自动将本地字幕加入独立字幕轨。
- 已验证关闭并重新打开原生草稿后，视频、音频和字幕均正常保留。
- 详细记录见 `docs/jianying-adapter-decision.md`。

### 5. 建立端到端兼容测试

已建立可重复执行的固定素材兼容测试。测试运行时使用 FFmpeg 动态生成小型红色视频、
蓝色视频和音频，不在仓库提交二进制素材；同一统一时间线会同时生成预览和剪映导入包。

```text
uv run pytest tests/e2e/test_fixed_material_compatibility.py -q
```

默认兼容测试验证：

- 预览及导入包媒体的总时长、画布和音视频流
- SRT 字幕文本和时间
- manifest 片段顺序、时长和连续性
- 同一 Timeline 生成的 FFmpeg 预览与剪映导入包兼容性

真实剪映 UI 测试使用 `jianying_ui` 标记，默认跳过且不会操作桌面。只有准备好允许清空和
覆盖的专用测试草稿后，才可显式执行：

```powershell
$env:VIDEO_AGENT_RUN_JIANYING_UI_E2E = "1"
$env:VIDEO_AGENT_JIANYING_E2E_PROJECT = "专用测试草稿名称"
uv run pytest -m jianying_ui tests/e2e/test_jianying_ui_opt_in.py -q
```

执行期间必须保持 Windows 解锁，并确保当前打开的是指定测试草稿。

## M1 完成标准

M1 只有满足以下条件才算完成：

1. 同一个统一时间线可以生成 FFmpeg 预览和剪映草稿。
2. 预览与剪映草稿的片段顺序、时长、音频和字幕基本一致。
3. 输入错误时返回结构化错误，不产生假成功。
4. 剪映适配逻辑与核心时间线模型解耦。
5. 已记录支持的剪映版本和已知限制。

## M2 当前进展

已实现 MCP Server 最小闭环：

- `project_create`
- `project_scan_materials`
- `edit_create`
- `edit_revise`
- `edit_render_preview`
- `task_get_status`

当前使用本地 SQLite 原子持久化，并会在首次启动时安全迁移和保留旧目录 JSON 备份；素材扫描和预览渲染已通过进程内线程池异步执行，并支持状态查询和取消请求。MCP Server 重启后会将遗留执行态任务安全收口为 `interrupted` 或 `cancelled`，不会假装继续执行。`edit_create` 已支持可配置 OpenAI-compatible 模型语义排序；`edit_create_logical` 只允许模型选择服务端可信完整句候选，模型不可用或结果非法时回退确定性规划。跨进程任务重放和自动重试尚未实现。

M2 的首个用户闭环是：

> 用户在 Cherry Studio 中输入自然语言需求，获得预览并导出剪映草稿。

## M3 与 M4 当前进展

M3 已完成素材片段分析闭环：

- `project_analyze_materials` 生成镜头片段、关键帧、可选转录、可选视觉摘要和标签。
- 镜头切分能力不可用时明确使用 whole-video fallback，不把整段视频误报为真实镜头。
- `material_search` 仅对可信片段字段执行本地确定性关键词排序。
- `edit_create` 优先使用可信片段边界创建时间线。
- `project_get_analysis_report` 返回能力状态、失败记录和限制。

M4 已完成：通过 `project_update` 固化历史成片目录和远程视觉分析授权，提供历史成片确定性分析、风格画像 Schema、证据可信度、版本化学习/查看/列表/修订。`edit_create(style_id/style_version)` 可应用画幅、目标时长、镜头节奏和开场节奏。

当前明确限制：

- 尚无向量或模型语义片段检索；片段搜索是本地确定性关键词检索。
- Whisper、视觉模型和 PySceneDetect 均为可选能力，不可用时报告会明确降级或失败；仅在 PySceneDetect 可用时产生可信历史节奏指标。
- 字幕、音乐、转场和调色风格规则仍为 unavailable，不会被 `edit_create` 应用。
- M5 已提供首版 Windows 安装程序、首次配置向导和安装/卸载冒烟验证。

## 已完成工作顺序

1. ~~将剪映导入、时间线组装和字幕添加封装为单个可恢复任务。~~
2. ~~增加前台窗口切换、有限重试、失败截图和坐标兜底。~~
3. ~~增加剪映版本、窗口尺寸、显示缩放和输入桌面检查。~~
4. ~~启动 M2 MCP Server，实现首批项目、编辑和任务状态工具。~~
5. ~~按 `docs/cherry-studio-mcp-setup.md` 完成 Cherry Studio 真实宿主调用验收。~~
6. ~~将当前 M1 固定素材纳入可重复执行的端到端兼容测试。~~
7. ~~增加每个 UI 自动化步骤的结构化证据和最终草稿写入后置条件。~~
8. ~~实现 MCP 异步任务、取消和安全的剪映导出工具。~~

### 可恢复剪映任务

以下命令依次执行媒体导入、字幕导入、时间线组装和字幕添加：

命令必须显式提供用户确认的目标草稿名称：

```powershell
uv run video-agent run-jianying-task output/m1-jianying-import-package-v2 M1-Native-Clone
```

任务进度保存在导入包内的 `.jianying-task.json`。步骤失败后再次执行同一命令，会跳过已完成步骤并从失败步骤继续；使用 `--reset` 可忽略已有进度重新执行。

当前恢复边界：

- 每个 UI 自动化步骤返回后立即持久化完成状态。
- 媒体和字幕导入失败后重试可能在素材库中产生重复素材，不影响后续时间线组装。
- 已验证最终原生草稿关键文件发生写入；尚未实现每个 UI 步骤的细粒度内容后置条件检测。
- 每个 UI 步骤保存 `verification` 和 `evidence`；依赖坐标兜底时不会标记为 `verified`。
- Windows 锁屏或输入桌面不可用时，任务会保留失败步骤；输入桌面恢复后再次执行同一命令即可继续。
- 剪映 10.7 不公开当前草稿名称，CLI 中的目标草稿名称属于用户显式确认，尚不能由 UI 自动化独立验证。

### 当前 MCP 工具

已实现并通过 stdio 协议级验收的工具：

- `project_create`
- `project_update`
- `project_scan_materials`
- `project_analyze_materials`
- `project_get_analysis_report`
- `project_analyze_finished_videos`
- `project_get_finished_video_report`
- `project_learn_style`
- `style_get`
- `style_list`
- `style_revise`
- `material_search`
- `edit_create`
- `edit_render_preview`
- `task_get_status`
- `task_cancel`
- `edit_export_jianying`

启动命令：

```powershell
uv run video-agent-mcp
```

已验证通过 MCP 协议创建项目、异步扫描真实 MP4、生成基础粗剪、渲染预览、查询任务状态并安全生成剪映导入包。

Cherry Studio 接入配置与首次真实验收步骤见 `docs/cherry-studio-mcp-setup.md`，可直接使用 `examples/cherry-studio-mcp.json`。

Cherry Studio `1.9.11` 已完成 18 个工具加载及扫描、分析、搜索、创建粗剪、修订粗剪、渲染新旧预览和生成剪映导入包的完整粗剪闭环真实宿主验收。

当前服务新增第 19 个工具 `edit_create_logical`。其完整句、去重、规划、字幕和剪映 2.0 导入包已通过自动化测试；Cherry Studio 与真实剪映 10.7 多片段组装仍需单独验收，不能沿用上述 18 工具验收结论。

当前限制：

- 异步任务仅在当前 MCP Server 进程内运行；服务重启后只会收口遗留任务状态，不会跨进程重放未完成任务。
- 取消不会强制终止正在运行的 FFmpeg，会在当前操作结束后收口为 `cancelled`。
- whole-material 的可配置模型排序可消费路径、技术元数据和已有描述；片段级搜索仍仅使用本地确定性关键词，不支持向量或模型语义片段检索。
- Whisper、视觉模型和 PySceneDetect 为可选能力；不可用或单片段失败时会保留基础片段并在报告中说明。
- 风格画像学习、查看、列表、修订及四类规则应用已接入 MCP；字幕、音乐、转场和调色仍 unavailable。
- 仅在 PySceneDetect 可用时产生可信历史节奏指标。
- SQLite 支持并发记录写入，但后台任务仍是单个 MCP Server 进程内执行，不支持跨进程任务重放。
- `edit_export_jianying` 仅生成导入包并返回高风险确认信息；实际 UI 自动化仍由用户确认后通过 CLI 执行。
- 剪映 UI 自动化已检查最终草稿写入，尚缺逐步骤可靠内容后置条件检测。

### 固定素材兼容测试

默认测试会动态生成红/蓝视频与音频，并验证同一统一时间线生成的 FFmpeg 预览和剪映导入包：

```powershell
uv run pytest -q tests/e2e/test_fixed_material_compatibility.py
```

真实剪映 UI E2E 默认跳过，只有显式授权测试草稿时才运行：

```powershell
$env:VIDEO_AGENT_RUN_JIANYING_UI_E2E='1'
$env:VIDEO_AGENT_JIANYING_E2E_PROJECT='M1-Native-Clone'
uv run pytest -q -m jianying_ui tests/e2e/test_jianying_ui_opt_in.py
```

已在剪映专业版 `10.7.0.14095` 上完成真实执行，结果为 `1 passed`。

已完成的安全边界：

- 项目创建时固化素材目录和输出目录授权。
- 扫描、创建剪辑和渲染预览时校验授权记录及路径。
- 拒绝记录篡改、素材与输出路径越权和符号链接逃逸。
