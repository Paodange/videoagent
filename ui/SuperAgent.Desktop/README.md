# SuperAgent 桌面演示版

该演示版采用 WPF + WebView2：WPF 负责桌面窗口、文件夹授权、Python 服务编排和剪映 UI 自动化，React 前端负责自然语言创作、真实任务进度、预览和片段修订。

当前 P0.4 已形成对话式真实闭环：配置并测试 OpenAI-compatible 文本模型、选择素材、点击一次“生成视频”，宿主随后自动扫描内容指纹、复用缓存、分析未完成的普通话素材、基于可信字幕生成创作建议和叙事方案、保护完整句并去重、创建逻辑粗剪与 FFmpeg 真实预览。对话页实时展示当前阶段、逐素材进度、文件名和耗时；素材工作区也可独立扫描和分析素材，实时展示总数、当前序号、文件名和百分比，完成后自动刷新素材状态与逐句转录。工作区还支持原视频查看、逐句文案校正、允许/优先/禁止使用偏好、片段删除/移动/裁剪、字幕同步修订，以及经用户确认后的剪映 10.7 UI 自动化导入。相同内容在改名、复制或跨项目后仍可复用自动分析缓存，人工校正只属于当前项目。

## 目录

- `WebApp`：WebView2 内运行的 React 界面。
- `Shell`：承载静态前端和 Windows 原生能力的 WPF 桌面壳。

## 本地构建

```powershell
cd ui\SuperAgent.Desktop\WebApp
npm run build
cd ..\Shell
dotnet run
```

WPF 构建会把 `WebApp/dist/client` 复制到输出目录的 `web` 文件夹，并通过 WebView2 虚拟域名加载，避免依赖本地 HTTP 服务。

## WebView2 消息约定

前端通过 `window.chrome.webview.postMessage` 发出以下消息：

- `choose-materials`：打开 Windows 素材文件夹选择器。
- `open-material`：重新选择素材目录。
- `start-generation`：统一执行扫描、缓存复用、自动分析、创作建议、叙事规划、完整句选段、去重、剪辑创建和预览渲染。
- `analyze-materials`：在素材工作区独立执行扫描、缓存复用和未完成素材分析，并持续回传逐素材进度。
- `load-material-workspace`：读取当前项目逐素材状态和可人工校正的逐句转录。
- `update-transcript-span`：保存或恢复单句人工校正文案，并设置允许、优先或禁止使用偏好。
- `complete-requirements`：先读取真实字幕创作建议，再使用已保存文本模型补全结构化创作约束；用户确认前不修改当前输入。
- `regenerate-narrative`：复用已分析文案，并引用上一版方案生成不同候选或不同结构的备选叙事。
- `cancel-generation`：取消当前可取消的视频处理任务。
- `revise-edit`：提交删除、移动或裁剪操作，并同步字幕和重新渲染预览。
- `import-jianying`：生成确定性导入包，经高风险确认后执行剪映 10.7 UI 自动化。
- `load-model-settings`：读取不包含API Key原文的模型设置。
- `test-model-settings`：使用尚未保存的参数测试模型连接。
- `save-model-settings`：保存文本模型、语音识别和AI降级策略。

宿主会返回 `materials-selected`、带 `progress/current/total/phase` 的 `workflow-status`、`material-workspace-loaded`、`transcript-span-updated`、`requirements-completed`、`generation-completed`、`revision-completed`、`model-settings-*`、`jianying-import-completed` 及对应失败或取消消息。剪映导入开始前必须输入当前已打开的目标草稿名称，并在原生警告框确认允许清空该草稿时间线；自动化执行期间不应操作剪映。

## P0 安全边界

- 只处理用户通过文件夹选择器授权的素材与项目输出目录。
- API Key 当前按 P0.1 决策保存在 `%LOCALAPPDATA%\SuperAgent\config.json`，WebView2 只接收“已配置”状态，不接收Key原文。
- AI 只能引用服务端提供的完整句候选ID；用户确认前不创建视频时间线。
- 素材创作建议只接收本地校验后的字幕摘录，并限制候选数量和总字符数；AI补全与素材建议都必须经用户确认后采用。
- 用户采用的AI补充约束会显示在主界面，并随首次规划、素材建议和备选规划传给后端；用户可随时清除。
- 文本模型默认请求超时为120秒，可通过 `VIDEO_AGENT_MODEL_TIMEOUT_SECONDS` 覆盖。需求补全、素材建议和叙事规划会持久化不包含提示词、字幕或凭据的调用状态、耗时和候选数量。
- 界面明确区分AI叙事与规则降级；规则降级不会再显示成“AI已生成”。“生成不同方案”会把上一版候选ID和备选序号传给模型；素材仍有未选候选但模型原样返回时会受控重试一次，连续重复不会冒充有效备选。
- “必须使用AI”开启后，模型缺失或调用失败会停止，不执行规则降级。
- 剪映 10.7 强制使用“导入包 + UI 自动化”，不直接写入加密草稿。
- 用户拒绝确认时保留导入包，不操作剪映；再次确认可复用该导入包。
- 剪映自动化会校验版本、窗口、显示缩放和目标草稿，并记录可恢复任务状态。
- 剪映自动化属于前台 GUI 操作，Windows 必须保持解锁；执行期间不提供不安全的中途取消。
