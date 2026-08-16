SuperAgent Windows 便携演示版

使用方法：
1. 完整解压 ZIP，不能只从压缩软件中直接运行 EXE。
2. 双击 SuperAgent.exe。
3. 在界面中选择素材目录；内置 faster-whisper small 会用于普通话转录。
4. 如需 AI 智能补全和叙事规划，请在“设置”中填写 OpenAI-compatible 文本模型。

已内置：
- SuperAgent WPF + WebView2 桌面界面
- Python 视频处理后端
- faster-whisper small 离线语音识别模型
- FFmpeg 与 FFprobe

运行要求：
- 64 位 Windows 10/11
- Microsoft Edge WebView2 Runtime（Windows 11 及多数 Windows 10 已预装）
- 建议至少 8GB 内存；首次分析会比缓存复用耗时更长

用户配置、缓存和日志保存在：
%LOCALAPPDATA%\SuperAgent
