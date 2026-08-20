# Video Agent 当前版本功能与使用说明

> 适用版本：当前源码运行版  
> 运行平台：Windows  
> 推荐宿主：Cherry Studio  
> 已提供 Windows 安装包；源码开发仍需要 Python 3.12、`uv`、FFmpeg 和 FFprobe。

## 1. 当前已经完成的功能

### 1.1 素材管理与分析

- 创建视频项目，并固化素材目录、输出目录和可选历史成片目录授权。
- 扫描 MP4、MOV、MKV、AVI、常见音频和图片素材。
- 使用 FFprobe 获取时长、分辨率、帧率、编码等技术信息。
- 使用 PySceneDetect 切分镜头；未安装时会明确降级为整段视频，不会伪装成镜头切分。
- 为视频片段抽取关键帧。
- 可选使用 faster-whisper 转录语音。
- 可选使用 OpenAI-compatible 视觉模型分析关键帧，生成摘要和标签。
- 输出素材分析报告、能力状态、失败原因和限制。

### 1.2 搜索、选材与剪辑

- 根据自然语言中的中英文关键词搜索转录、视觉摘要、标签和素材相对路径。
- 根据可信片段起止时间创建剪辑，不再固定从素材开头截取。
- 没有片段分析结果时，自动降级为整素材选材。
- 可选使用 OpenAI-compatible 文本模型进行整素材语义排序。
- 模型不可用或结果不合法时，自动回退到本地关键词排序。
- 保存选材分数、原因、命中关键词和降级原因。
- 支持对单视频轨粗剪执行删除、调序、裁剪和可信片段替换；修订生成新剪辑并保留原版本。
- 新增普通话单人口播逻辑粗剪：保护完整句、确定性去重、叙事槽位规划、素材不足提示和最终字幕时间映射。
- 逻辑粗剪要求素材分析已保存可靠逐句转录；模型不可用时按原始可信顺序保守降级，不伪造台词。
- 使用 FFmpeg 渲染剪辑预览。

### 1.3 个人风格学习

- 分析用户授权目录下的历史成片。
- 学习并保存以下风格规则：
  - 常用画幅。
  - 目标视频时长。
  - 典型镜头时长。
  - 镜头长度分布和节奏。
  - 前三秒开场节奏。
- 风格结论包含证据、可信度、状态和限制。
- 单条成片只形成观察；证据不足的规则不会自动应用。
- 支持查看、列出、修订、禁用风格规则，并保留历史版本。
- 创建新剪辑时可以指定风格画像和版本。

当前不会虚构字幕样式、音乐风格、转场和调色偏好，这些规则会明确标记为 `unavailable`。

### 1.4 剪映接入

- 从统一时间线生成剪映导入包。
- 2.0 导入包可包含独立视频片段、逐片段原声和 SRT 字幕；传统背景音频仍兼容。
- 支持通过 UI 自动化完成：
  - 打开指定剪映草稿。
  - 导入媒体和字幕。
  - 组装时间线。
  - 将本地字幕加入时间线。
- 剪映自动化任务支持保存进度和失败后继续执行。

`edit_export_jianying` 只生成安全导入包。清空并组装剪映时间线属于高风险操作，必须由用户确认后通过 CLI 执行。

### 1.5 安全、诊断与恢复

- SQLite 本地持久化。
- 校验项目目录授权、素材引用、输出路径和符号链接逃逸。
- 可通过试用配置限制允许读取和写入的根目录。
- 云模型默认需要显式授权；本地模型模式只允许回环地址。
- 模型错误、诊断信息中的 API Key、绝对路径、提示词和模型响应会被脱敏。
- 支持环境自检、安全诊断包、数据库备份和恢复。

## 2. 尚未完成的功能

- 自动升级流程。
- API Key 的 Windows Credential Manager 安全存储。
- 向量检索和模型语义片段检索。
- 自动发布到视频平台。
- 拉取播放、完播、互动等平台数据。
- 根据平台播放数据自动优化剪辑策略。
- 从用户在剪映中的修改反向学习风格。
- 字幕样式、音乐、转场和调色风格学习。
- 跨剪映版本的稳定兼容承诺；当前真实验证版本为剪映专业版 `10.7.x`。

## 3. 安装与自检

普通用户直接运行 `SuperAgent-Setup-0.1.0.exe`，按首次配置向导选择素材目录、输出目录和可选模型。安装包已内置 FFmpeg、FFprobe、剪映 UI 自动化和 faster-whisper 运行环境，详细步骤见 [SuperAgent Windows 安装说明](windows-installation.md)。

源码开发时，在 PowerShell 中执行：

```powershell
cd C:\Project\SuperAgent
uv sync --extra dev
uv run video-agent doctor
```

如果需要镜头切分、语音转录和剪映 UI 自动化，可安装对应可选依赖：

```powershell
uv sync --extra dev --extra analysis --extra transcription --extra automation
```

输出 JSON 自检报告：

```powershell
uv run video-agent doctor --json
```

## 4. 推荐使用方式：通过 Cherry Studio 使用

### 4.1 配置 MCP Server

在 Cherry Studio 中导入或手动添加以下 MCP stdio 配置：

```json
{
  "mcpServers": {
    "video-agent": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\Project\\SuperAgent",
        "run",
        "video-agent-mcp"
      ],
      "env": {
        "VIDEO_AGENT_DATA_DIR": "C:\\Project\\SuperAgent\\.video-agent-data"
      }
    }
  }
}
```

修改配置后，重启或重新连接 Cherry Studio 中的 `video-agent` MCP Server。正常情况下可以看到 19 个工具。

### 4.2 最短可用流程

可以直接在 Cherry Studio 中对模型描述任务，例如：

> 创建一个视频项目，素材目录是 `C:\VideoAgentTest\materials`，输出目录是 `C:\VideoAgentTest\output`。扫描素材后，根据“海边日落氛围短片”的需求创建剪辑，并渲染预览。

模型应依次调用：

1. `project_create`
2. `project_scan_materials`
3. `task_get_status`
4. `edit_create`
5. `edit_create_logical`
6. `edit_revise`
6. `edit_render_preview`
7. `task_get_status`

扫描和渲染是异步任务。工具返回 `task_id` 后，需要使用 `task_get_status` 等待状态变为 `completed`。

### 4.3 完整素材分析流程

推荐调用顺序：

1. `project_create`：创建项目。
2. `project_scan_materials`：扫描素材。
3. `project_analyze_materials`：分析镜头、关键帧、转录和视觉内容。
4. `project_get_analysis_report`：查看能力状态、失败和限制。
5. `material_search`：搜索相关素材片段。
6. `edit_create`：根据自然语言需求创建片段级剪辑。
7. `edit_create_logical`：使用逐句转录创建完整句保护、去重并带字幕轨的逻辑口播剪辑。
8. `edit_revise`：根据预览反馈删除、调序、裁剪或替换片段。
8. `edit_render_preview`：渲染修订后的预览。

`project_analyze_materials` 的常用参数：

```json
{
  "project_id": "project_xxx",
  "force": false,
  "enable_transcription": true,
  "enable_vision": true
}
```

未配置转录或视觉模型时，基础片段分析仍会完成，并在报告中说明能力不可用。

### 4.4 风格学习流程

创建项目时可以同时授权历史成片目录：

```json
{
  "name": "我的 Vlog",
  "materials_dir": "C:\\VideoAgent\\materials",
  "output_dir": "C:\\VideoAgent\\output",
  "finished_videos_dir": "C:\\VideoAgent\\finished",
  "allow_remote_visual_analysis": false
}
```

推荐调用顺序：

1. `project_analyze_finished_videos(project_id, "vlog")`
2. `task_get_status`
3. `project_get_finished_video_report`
4. `project_learn_style(project_id, "vlog")`
5. `style_get` 或 `style_list`
6. `edit_create`，指定 `style_id`，也可以指定历史 `style_version`

示例：

```json
{
  "project_id": "project_xxx",
  "requirement": "制作一个轻松自然的旅行开场",
  "max_clip_duration_ms": 5000,
  "style_id": "default"
}
```

历史成片节奏分析需要 PySceneDetect。没有可信镜头边界时，不会生成可用于学习的节奏指标。

### 4.5 导出并导入剪映

先在 Cherry Studio 中调用：

```json
{
  "edit_id": "edit_xxx",
  "project_name": "我的测试草稿"
}
```

工具 `edit_export_jianying` 会生成导入包，并返回后续 CLI 参数。

然后：

1. 在剪映中创建或打开目标草稿。
2. 确认草稿名称和即将被清空的时间线。
3. 保持 Windows 解锁、剪映可操作。
4. 在 PowerShell 中执行返回的命令，例如：

```powershell
uv run video-agent run-jianying-task C:\VideoAgent\output\edit_xxx-jianying 我的测试草稿
```

任务失败后再次执行同一命令，会从失败步骤继续。查看状态：

```powershell
uv run video-agent jianying-task-status C:\VideoAgent\output\edit_xxx-jianying
```

## 5. 可选模型配置

### 5.1 整素材文本语义排序

```powershell
$env:VIDEO_AGENT_MODEL_BASE_URL = "https://your-provider.example/v1"
$env:VIDEO_AGENT_MODEL_API_KEY = "your-api-key"
$env:VIDEO_AGENT_MODEL = "your-model"
```

该模型只用于整素材排序。片段搜索当前仍是本地确定性关键词检索。

### 5.2 本地语音转录

```powershell
$env:VIDEO_AGENT_WHISPER_MODEL = "small"
$env:VIDEO_AGENT_WHISPER_DEVICE = "auto"
$env:VIDEO_AGENT_WHISPER_COMPUTE_TYPE = "default"
```

只有显式配置 `VIDEO_AGENT_WHISPER_MODEL` 后才会加载 faster-whisper，避免默认下载模型。

### 5.3 关键帧视觉分析

```powershell
$env:VIDEO_AGENT_VISION_BASE_URL = "https://your-provider.example/v1"
$env:VIDEO_AGENT_VISION_API_KEY = "your-api-key"
$env:VIDEO_AGENT_VISION_MODEL = "your-vision-model"
```

远程视觉分析还需要试用配置和项目配置同时授权。

## 6. 试用安全配置

不设置 `VIDEO_AGENT_TRIAL_CONFIG` 时，为兼容当前开发流程，不强制预批准根目录。准备交给其他用户试用时，建议创建严格配置：

```json
{
  "mode": "offline",
  "allowed_material_roots": [
    "C:\\VideoAgent\\materials",
    "C:\\VideoAgent\\finished"
  ],
  "allowed_output_roots": [
    "C:\\VideoAgent\\output"
  ],
  "allow_cloud_model": false,
  "allow_remote_visual_analysis": false,
  "diagnostics_screenshots": false,
  "telemetry": false,
  "log_retention_days": 14,
  "log_max_size_bytes": 10485760
}
```

在 Cherry Studio MCP 配置的 `env` 中加入：

```json
{
  "VIDEO_AGENT_TRIAL_CONFIG": "C:\\VideoAgent\\config\\trial.json"
}
```

支持的模式：

- `offline`：不创建远程模型适配器。
- `local_model`：仅允许 `localhost`、`127.0.0.1` 或其他回环地址。
- `cloud_model`：必须同时设置 `allow_cloud_model: true`。

当前 API Key 仍通过环境变量提供，尚未接入 Windows Credential Manager。不要把包含 API Key 的配置文件提交到版本库或发送给他人。

## 7. CLI 常用命令

```powershell
# 环境自检
uv run video-agent doctor --json

# 生成默认不包含路径、提示词、截图和数据库的安全诊断包
uv run video-agent diagnostics collect C:\VideoAgent\diagnostics.zip

# 备份 SQLite 数据库
uv run video-agent backup C:\VideoAgent\backup.zip

# 恢复备份；覆盖前会自动备份当前数据库
uv run video-agent restore C:\VideoAgent\backup.zip

# 查看全部 CLI 命令
uv run video-agent --help
```

## 8. 当前 MCP 工具

| 工具 | 用途 |
| --- | --- |
| `project_create` | 创建项目并授权目录 |
| `project_update` | 更新历史成片目录和远程视觉授权 |
| `project_scan_materials` | 异步扫描素材 |
| `project_analyze_materials` | 异步分析素材片段 |
| `project_get_analysis_report` | 查看素材分析报告 |
| `project_analyze_finished_videos` | 异步分析历史成片 |
| `project_get_finished_video_report` | 查看历史成片分析报告 |
| `project_learn_style` | 学习并创建新风格画像版本 |
| `style_get` | 查看指定或当前画像版本 |
| `style_list` | 列出项目画像 |
| `style_revise` | 修订或禁用风格规则 |
| `material_search` | 搜索可信素材片段 |
| `edit_create` | 创建基础或风格化剪辑 |
| `edit_create_logical` | 创建完整句保护、去重、叙事规划和字幕同步的普通话口播剪辑 |
| `edit_revise` | 创建保留原版本的受控剪辑修订 |
| `edit_render_preview` | 异步渲染预览 |
| `edit_export_jianying` | 生成剪映导入包 |
| `task_get_status` | 查询异步任务 |
| `task_cancel` | 请求取消异步任务 |

## 9. 使用注意事项

- Windows 安装版适合首批受控试用；正式公开分发前仍需代码签名和更多干净环境验证。
- 保持素材和输出目录稳定；创建项目后移动素材可能导致任务失败。
- Windows 锁屏时，剪映 UI 自动化无法继续操作。
- 剪映 UI 自动化可能受剪映版本、窗口大小和显示缩放影响。
- 自动化执行前必须确认目标草稿；组装时间线会清空草稿当前时间线。
- MCP 异步任务在当前进程内执行。服务重启后会收口遗留状态，但不会自动重放任务。
- 取消请求不会强制中断正在执行的 FFmpeg 命令，会在当前操作结束后收口。
- 云模型候选不会发送绝对素材路径，但启用云模型前仍应确认素材描述和关键帧是否允许上传。

## 10. 当前验证状态

- M2、M3、M4 核心闭环已经完成。
- M5 已完成试用目录权限、云模型授权、敏感信息脱敏、环境诊断、数据库备份和恢复基础。
- 当前自动化测试基线：`241 passed, 3 skipped`。
- Cherry Studio `1.9.11` 已完成包含素材分析、粗剪修订、预览和剪映导入包生成的完整粗剪闭环真实宿主验收。
- `edit_create_logical` 与剪映 2.0 可编辑导入包已完成自动化测试，尚未完成 Cherry Studio 与真实剪映 10.7 多片段桌面验收。
- 已完成 Windows 安装程序、首次配置向导、内置 FFmpeg 和安装/卸载冒烟验证。
