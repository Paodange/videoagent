# SuperAgent 桌面演示版

该演示版采用 WPF + WebView2：WPF 负责桌面窗口、文件夹授权、Python 服务编排和剪映 UI 自动化，React 前端负责自然语言创作、真实任务进度、预览和片段修订。

当前 P0 已形成单项目真实闭环：选择素材、扫描和普通话转录、完整句与逻辑叙事粗剪、FFmpeg 真实预览、片段删除/移动/裁剪、字幕同步修订，以及经用户确认后的剪映 10.7 UI 自动化导入。视频片段和对应原声以独立媒体导入，进入剪映后仍可继续精修。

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
- `start-generation`：执行扫描、转录、逻辑粗剪和预览渲染。
- `cancel-generation`：取消当前可取消的视频处理任务。
- `revise-edit`：提交删除、移动或裁剪操作，并同步字幕和重新渲染预览。
- `import-jianying`：生成确定性导入包，经高风险确认后执行剪映 10.7 UI 自动化。

宿主会返回 `materials-selected`、`workflow-status`、`generation-completed`、`revision-completed`、`jianying-import-completed` 及对应失败或取消消息。剪映导入开始前必须输入当前已打开的目标草稿名称，并在原生警告框确认允许清空该草稿时间线；自动化执行期间不应操作剪映。

## P0 安全边界

- 只处理用户通过文件夹选择器授权的素材与项目输出目录。
- 剪映 10.7 强制使用“导入包 + UI 自动化”，不直接写入加密草稿。
- 用户拒绝确认时保留导入包，不操作剪映；再次确认可复用该导入包。
- 剪映自动化会校验版本、窗口、显示缩放和目标草稿，并记录可恢复任务状态。
- 剪映自动化属于前台 GUI 操作，Windows 必须保持解锁；执行期间不提供不安全的中途取消。
