# Cherry Studio MCP 接入指南

本文用于在 Windows 上将当前仓库的 Video Agent MCP Server 接入 Cherry Studio。服务使用 MCP `stdio` 传输，本地素材和项目记录不会经过远程 MCP 服务。

## 前置条件

- 已安装 Python 3.12、`uv`、FFmpeg 和 FFprobe。
- 仓库位于 `C:\Project\SuperAgent`。
- Cherry Studio 可以访问素材目录、输出目录和数据目录。
- 首次启动前在 PowerShell 中完成依赖安装和服务自检：

```powershell
cd C:\Project\SuperAgent
uv sync --extra dev
uv run video-agent doctor
uv run video-agent-mcp
```

最后一个命令启动后会等待 MCP 客户端输入，不输出普通提示属于正常现象；按 `Ctrl+C` 退出。

## Cherry Studio 配置

在 Cherry Studio 的 MCP Server 配置中新增 stdio 服务。可使用 [示例配置](../examples/cherry-studio-mcp.json)：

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

配置说明：

- `command`：要求 `uv.exe` 已加入当前用户的 `PATH`。若 Cherry Studio 找不到命令，可替换为 `uv.exe` 的绝对路径。
- `--directory`：让 `uv` 在仓库目录中解析项目和启动脚本，无需依赖 Cherry Studio 的工作目录设置。
- `VIDEO_AGENT_DATA_DIR`：保存项目、素材索引、剪辑和任务 SQLite 数据库。首次升级会自动迁移并保留旧 JSON 备份，建议使用固定目录并做好备份。
- whole-material 可选模型排序通过 `VIDEO_AGENT_MODEL_BASE_URL`、`VIDEO_AGENT_MODEL_API_KEY` 和 `VIDEO_AGENT_MODEL` 配置 OpenAI-compatible 模型；未配置或调用失败时会记录原因并回退关键词排序。该配置不提供模型语义片段检索。
- Cherry Studio 修改配置后应重启或重新连接该 MCP Server。

## 首次真实验收

准备一个只包含少量测试视频的素材目录，例如 `C:\VideoAgentTest\materials`，并创建空输出目录 `C:\VideoAgentTest\output`。

1. 在 Cherry Studio 中确认 `video-agent` 已连接，并能看到以下 19 个工具：`project_create`、`project_update`、`project_scan_materials`、`project_analyze_materials`、`project_get_analysis_report`、`project_analyze_finished_videos`、`project_get_finished_video_report`、`project_learn_style`、`style_get`、`style_list`、`style_revise`、`material_search`、`edit_create`、`edit_create_logical`、`edit_revise`、`edit_render_preview`、`edit_export_jianying`、`task_get_status`、`task_cancel`。
2. 调用 `project_create`，参数示例：

```json
{
  "name": "Cherry Studio 首次验收",
  "materials_dir": "C:\\VideoAgentTest\\materials",
  "output_dir": "C:\\VideoAgentTest\\output"
}
```

3. 保存返回的 `project_id`，调用 `project_scan_materials`；工具会先返回 `queued`，使用 `task_get_status` 等待状态变为 `completed`，并确认 `result.count` 大于零。
4. 使用同一 `project_id` 调用 `edit_create`，需求填写“将素材按顺序制作成短视频”；保存返回的 `edit_id`。
5. 调用 `edit_revise`，使用删除、调序、裁剪或可信片段替换操作修改粗剪；保存新返回的 `edit_id`，并确认原剪辑仍可读取。
6. 对修订后的 `edit_id` 调用 `edit_render_preview`，使用 `task_get_status` 等待任务状态变为 `completed`。
7. 使用返回的 `task_id` 调用 `task_get_status`，确认状态与结果一致。
8. 在输出目录打开 `<edit_id>-preview.mp4`，检查修订后的片段顺序、画面和总时长。
9. 调用 `edit_export_jianying`，确认新版剪映返回导入包和待确认 CLI 参数；实际清空草稿仍需用户确认。
10. 检查 `VIDEO_AGENT_DATA_DIR` 下已生成 `records.sqlite3` 数据库。

首次验收通过标准：Cherry Studio 能完成“创建项目 -> 扫描和分析素材 -> 创建粗剪 -> 修订粗剪 -> 渲染预览 -> 导出剪映”闭环。

## 真实宿主验收记录

2026-06-11 已在 Cherry Studio `1.9.11` 完成真实宿主验收：

- 通过 `cherrystudio://mcp/install` 导入 stdio 配置，并完成外部 MCP 信任确认。
- Cherry Studio 成功启动 `uv --directory C:\Project\SuperAgent run video-agent-mcp`。
- MCP 设置页成功加载当时 M2 的 7 个工具及其参数结构；当前服务已注册 19 个工具，`edit_create_logical` 尚未记录 Cherry Studio 全流程真实宿主验收。
- 通过 Cherry Studio 本地 MCP 代理完成 `initialize`、`tools/list` 和 `tools/call`。
- `project_create` 返回 `isError: false`，并在 `.video-agent-data\records.sqlite3` 持久化项目记录。
- 配置新的模型 API Key 后，DeepSeek 模型普通推理通过，并能根据自然语言主动生成 `project_create` 工具调用。
- 模型工具调用经 Cherry Studio MCP 代理执行成功；工具结果回传模型后，模型能够正确确认创建结果。
- Video Agent Model Gateway 已使用真实 DeepSeek 模型完成语义排序验收，能够根据素材描述识别符合需求的素材；模型结果不合法时不会覆盖可信素材记录。

Cherry Studio 动态新增 MCP 后，本地 `/v1/mcps` API 可能暂时不显示新服务；正常重启 Cherry Studio 后会完成同步，不影响设置页直接连接。

2026-06-15 已通过 Cherry Studio 本地 MCP 代理完成 18 个工具加载及完整粗剪闭环验收，包括扫描、分析、搜索、创建粗剪、修订粗剪、渲染新旧预览和生成剪映导入包。验收记录见 [MVP 真实宿主验收报告](mvp-host-validation-report.md)。

## 当前限制

- 扫描和渲染使用进程内异步线程池；服务退出后不会恢复未完成任务。
- `material_search` 对片段转录、视觉摘要、标签和素材路径执行本地确定性关键词检索；尚无向量或模型语义片段检索。
- `edit_create` 可使用可信片段边界和可选 `style_id`/`style_version`；whole-material 选材可配置模型排序，并在不可用时诚实回退关键词排序。
- `edit_create_logical` 要求可靠逐句转录，输出完整句视频片段、逐片段原声和重映射字幕；模型不可用时诚实回退确定性规划。
- `edit_revise` 仅支持单视频轨粗剪的删除、调序、裁剪和可信片段替换；每次修订创建新剪辑并保留原版本。
- Whisper、视觉模型和 PySceneDetect 为可选能力；不可用时素材分析报告会明确标记降级或失败，仅在 PySceneDetect 可用时产生可信历史节奏指标。
- 历史成片授权与确定性分析、画像版本化学习/查看/列表/修订已提供；画像可应用画幅、目标时长、镜头节奏和开场节奏，字幕、音乐、转场和调色仍 unavailable。
- 已提供 Windows 安装程序和首次配置向导；正式公开分发前仍需代码签名和更多干净环境验证。
- 当前使用本地 SQLite 原子持久化；后台任务仍由单个 MCP Server 进程执行，不支持跨进程任务重放。
- `edit_export_jianying` 只生成安全导入包；会清空时间线的 UI 自动化必须由用户确认后通过 CLI 执行。
- 已固化项目素材与输出目录授权，并校验记录篡改、素材引用越权、输出路径越权和符号链接逃逸。

## 故障排查

### Cherry Studio 显示服务启动失败

```powershell
Get-Command uv
uv --directory C:\Project\SuperAgent run video-agent-mcp
```

若 `Get-Command uv` 失败，将配置中的 `command` 改为 `uv.exe` 的绝对路径。若依赖缺失，执行：

```powershell
uv --directory C:\Project\SuperAgent sync --extra dev
```

### 工具列表为空或连接后立即断开

- 确认 `args` 中包含 `run` 和 `video-agent-mcp`。
- 不要让 MCP Server 向标准输出写入普通调试文本，stdio 协议会因此损坏。
- 在 Cherry Studio 中重启 MCP Server，并查看其启动日志。

### 扫描任务完成但素材数量为零

- 确认素材目录存在，并包含 MP4、MOV、MKV、AVI 等受支持文件。
- 执行 `uv --directory C:\Project\SuperAgent run video-agent doctor` 检查 FFmpeg 和 FFprobe。
- 查看扫描任务的 `result.failed` 数量；单个损坏素材不会令整个扫描任务失败。

### 预览渲染失败

- 使用 `task_get_status` 查看失败消息。
- 确认原始素材没有被移动或删除，输出目录可写。
- 在 PowerShell 中运行 `ffmpeg -version` 和 `ffprobe -version`。

### 数据记录写入了意外目录

确认 Cherry Studio 配置中的 `VIDEO_AGENT_DATA_DIR` 为绝对路径。未设置时，服务默认写入当前用户目录下的 `.video-agent`。
