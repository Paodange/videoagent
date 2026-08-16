# SuperAgent Windows 安装说明

## 普通用户使用便携包

1. 完整解压 `SuperAgent-Portable-win-x64.zip`。
2. 双击解压目录中的 `SuperAgent.exe`，程序会自动启动内置 Python 桥接服务。
3. 在 WPF 界面选择素材目录并开始分析或生成视频。
4. 便携包已携带 `faster-whisper small`，普通话转录不需要首次联网下载。
5. AI 智能补全和叙事规划仍需在设置页配置 OpenAI-compatible 文本模型。

便携目录主要包含：

```text
SuperAgent.exe
SuperAgent-Bridge.exe
models\whisper\small
_internal\tools\ffmpeg.exe
_internal\tools\ffprobe.exe
web
```

用户配置、运行数据和下载的模型默认保存在：

```text
%LOCALAPPDATA%\SuperAgent
```

便携包已内置自包含 .NET 桌面运行时、Python 后端、FFmpeg、FFprobe、剪映 UI 自动化能力和 faster-whisper small，不要求用户安装 Python、.NET、`uv` 或 FFmpeg。目标系统需要 Microsoft Edge WebView2 Runtime；Windows 11 及多数仍受支持的 Windows 10 系统已预装。

## 模型与隐私

- 默认离线模式不会调用云模型。
- 历史成片目录用于学习已有视频的画幅、时长和剪辑节奏；SuperAgent 只读取，不会修改其中的视频。
- 启用云端视觉分析后，会上传抽取的关键帧，不会上传完整视频文件。
- 内置阿里云百炼预设：文本模型 `qwen-plus`，视觉模型 `qwen-vl-plus`。
- 内置小米 MiMo 预设：文本和视觉分析均使用多模态模型 `mimo-v2.5-pro`。
- 便携包默认携带约 500 MB 的 faster-whisper `small`；`large-v3-turbo` 仍需单独准备。
- 当前版本的云模型 API Key 保存在 `%LOCALAPPDATA%\SuperAgent\config.json`，尚未接入 Windows Credential Manager。

## 使用与清理

- 每次直接运行便携目录中的 `SuperAgent.exe`。
- 剪映 UI 自动化要求 Windows 保持解锁，并可能受剪映版本、窗口大小和显示缩放影响。
- 删除便携目录即可移除程序；用户配置和缓存仍保留在 `%LOCALAPPDATA%\SuperAgent`，如需彻底清理可另行删除。

## 开发者构建

构建环境需要 Windows x64、Python 3.12、`uv`、FFmpeg/FFprobe 和 Inno Setup 6。执行：

```powershell
.\packaging\build-windows.ps1
```

构建输出：

```text
dist\SuperAgent
dist\SuperAgent-Portable-win-x64.zip
dist\installer\SuperAgent-Setup-0.1.0.exe
```

仅构建便携目录：

```powershell
.\packaging\build-windows.ps1 -SkipInstaller
```

## 发布前验收清单

- 在未安装 Python、.NET、`uv` 和 FFmpeg 的干净 Windows 11 环境解压。
- 双击 `SuperAgent.exe` 后 WPF 界面和内置桥接服务能够同时启动。
- 设置页默认显示 `small` 语音模型，断网时仍能加载内置模型。
- 素材扫描、转录、预览、逻辑剪辑和字幕导入完整流程通过。
- 用户明确确认后，再验证剪映 UI 自动化写入测试草稿。
- 正式分发前为主程序和桥接程序添加代码签名。
