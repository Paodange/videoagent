# SuperAgent Windows 安装说明

## 普通用户安装

1. 双击 `SuperAgent-Setup-0.1.0.exe`，按安装向导完成安装。
2. 安装完成后会自动打开首次配置向导。
3. 选择原始素材目录、生成结果目录，以及可选的历史成片目录。
4. 默认选择离线模式即可开始使用；需要云端视频分析时，可选择阿里云百炼或小米 MiMo 并填写 API Key。
5. 按需要选择语音识别模型。SuperAgent 已内置 faster-whisper 运行环境，模型会在首次配置时在线下载。
6. 完成配置后，在 Cherry Studio 中确认导入 SuperAgent MCP 服务。

安装程序默认安装到：

```text
%LOCALAPPDATA%\Programs\SuperAgent
```

用户配置、运行数据和下载的模型默认保存在：

```text
%LOCALAPPDATA%\SuperAgent
```

安装包已内置 FFmpeg、FFprobe、剪映 UI 自动化能力和 faster-whisper 运行环境，不要求用户安装 Python、`uv` 或 FFmpeg。

## 模型与隐私

- 默认离线模式不会调用云模型。
- 历史成片目录用于学习已有视频的画幅、时长和剪辑节奏；SuperAgent 只读取，不会修改其中的视频。
- 启用云端视觉分析后，会上传抽取的关键帧，不会上传完整视频文件。
- 内置阿里云百炼预设：文本模型 `qwen-plus`，视觉模型 `qwen-vl-plus`。
- 内置小米 MiMo 预设：文本和视觉分析均使用多模态模型 `mimo-v2.5-pro`。
- faster-whisper 模型按需下载；`small` 约 500 MB，`large-v3-turbo` 约 1.6 GB。
- 当前版本的云模型 API Key 保存在 `%LOCALAPPDATA%\SuperAgent\config.json`，尚未接入 Windows Credential Manager。

## 使用与卸载

- 从开始菜单或桌面快捷方式打开“SuperAgent”，可重新运行配置向导。
- 剪映 UI 自动化要求 Windows 保持解锁，并可能受剪映版本、窗口大小和显示缩放影响。
- 可从 Windows“已安装的应用”中卸载 SuperAgent。卸载程序不会自动删除 `%LOCALAPPDATA%\SuperAgent` 中的用户配置和运行数据。

## 开发者构建

构建环境需要 Windows x64、Python 3.12、`uv`、FFmpeg/FFprobe 和 Inno Setup 6。执行：

```powershell
.\packaging\build-windows.ps1
```

构建输出：

```text
dist\SuperAgent
dist\installer\SuperAgent-Setup-0.1.0.exe
```

仅构建便携目录：

```powershell
.\packaging\build-windows.ps1 -SkipInstaller
```

## 发布前验收清单

- 在未安装 Python、`uv` 和 FFmpeg 的干净 Windows 11 环境安装。
- 首次配置向导可保存离线配置并生成 Cherry Studio MCP 配置。
- `SuperAgent-CLI.exe doctor --json` 返回 `"ready": true`。
- Cherry Studio 能连接 `SuperAgent-MCP.exe` 并加载工具。
- 用户明确确认后，再验证剪映 UI 自动化写入测试草稿。
- 从 Windows“已安装的应用”完成卸载。
- 正式分发前为安装程序和可执行文件添加代码签名。
