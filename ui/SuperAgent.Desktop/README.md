# SuperAgent 桌面演示版

该演示版采用 WPF + WebView2：WPF 负责桌面窗口、文件夹选择和后续剪映 UI 自动化接入，React 前端负责自然语言创作、素材概览、Agent 处理进度与方案预览。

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
- `open-material`：查看或更换某个素材分组。
- `import-jianying`：进入剪映 10.7 UI 自动化交接节点。

宿主选择目录后返回 `materials-selected`，包含 `path` 和 `name`。当前演示版的剪映导入消息以确认窗口表现，下一阶段可直接连接仓库现有的草稿生成与 UI 自动化命令。
