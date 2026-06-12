# Jianying Adapter 技术验证记录

> 验证日期：2026-06-10  
> 当前结论：`capcut-cli` 可用于结构研究，但其 JianYing 5.9 macOS 模板无法被 Windows 剪映 10.7 打开。

## 候选方案

### capcut-cli

- MIT 许可证。
- 提供独立 CLI，适合由 Python Adapter 调用。
- 支持创建草稿、添加视频、音频、文字、字幕和基础效果。
- 提供 `--jianying` 命名空间、`lint`、`doctor` 和版本检测。
- 无需将其内部数据模型引入 Video Agent 核心。

### CapCutAPI

- Apache-2.0 许可证。
- 提供 REST API 和 MCP Server。
- 仓库包含 CapCut 与剪映草稿模板。
- 实现范围较大，与 Video Agent 自身 MCP Server 存在能力重叠。

### pyJianYingDraft

- Python API 与本项目技术栈一致。
- 支持较丰富的草稿编辑能力。
- 剪映 6 及以上版本的部分草稿读取能力受加密影响。
- 许可证和长期商业使用条件需要进一步确认。

## 已完成验证

使用 `capcut-cli@0.9.0` 与 CapCutAPI 的 `template_jianying` 完成以下操作：

1. 创建剪映草稿目录。
2. 添加视频片段。
3. 添加背景音频并设置音量。
4. 添加文字片段。
5. 使用 `lint` 检查草稿结构。

以上操作均返回成功，草稿结构检查无错误。

## 已发现问题

### Windows 绝对素材路径处理错误

直接传入 `C:\...` 绝对素材路径时，`capcut-cli@0.9.0` 会将其错误拼接到当前工作目录：

```text
C:\Project\SuperAgent/C:\Users\...\video.mp4
```

验证确认：将命令工作目录设置为草稿根目录，并传入相对素材路径，可以规避此问题。

第一版 Adapter 必须：

- 固定命令工作目录。
- 将素材绝对路径转换为相对于工作目录的路径。
- 导出后检查草稿中记录的素材路径。
- 使用 `lint` 做结构检查。

### 依赖基准模板

`capcut-cli init` 需要一个可用的草稿模板。其 npm 包默认模板路径在当前环境中不可用。

第一版 Adapter 必须显式接收模板目录，并维护：

- 模板来源
- 适用剪映版本
- 模板哈希
- 兼容性验证结果

## 当前决策

第一版 `JianyingAdapter` 使用外部 CLI 适配模式：

```text
Unified Timeline
      |
      v
JianyingAdapter
      |
      v
capcut-cli + versioned Jianying template
```

核心层不得直接依赖 `capcut-cli` 的草稿结构。后续若兼容性不足，可以在不修改统一时间线和 MCP 工具的情况下替换为 CapCutAPI、自研转换器或其他实现。

当前已实现第一版 `CapCutCliAdapter`，负责模板初始化、相对素材路径转换、视频与音频片段添加、源素材裁剪、字幕添加和草稿结构检查。

实际使用 Windows 剪映 10.7 打开生成草稿时，剪映提示草稿内容损坏。因此在获得并验证 Windows 剪映 10.7 原生模板前，禁止将该 Adapter 视为可用的剪映导出方案。

进一步分析 Windows 剪映 10.7 原生草稿确认：根草稿和具体时间线的 `draft_content.json` 均已加密，明文 `template.tmp` 不包含真实编辑内容。因此 `capcut-cli`、CapCutAPI 和传统明文草稿修改方案无法直接支持该版本。

当前建议将 Windows 剪映 10.7 接入路线切换为桌面 UI 自动化，并保留 FFmpeg 预览和统一时间线作为确定性核心。

## 当前 UI 自动化方案

已在 Windows 剪映专业版 10.7.0.14095 上验证以下路线：

```text
Unified Timeline
      |
      v
确定性剪映导入包
      |
      v
原生草稿副本 + UI 自动化组装
      |
      v
剪映保存加密草稿
```

已实现 `run-jianying-task` 可恢复任务，将媒体导入、字幕导入、时间线组装和字幕添加串成一次调用，并在导入包内持久化步骤状态。

下一步需要补充前台窗口切换、操作重试、结果检测、失败截图，以及剪映版本和显示环境检查。
