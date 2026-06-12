# 固定素材兼容测试

端到端兼容测试不提交二进制媒体文件。`tests/e2e/conftest.py` 在每次运行时使用
FFmpeg 动态生成红色视频、蓝色视频和正弦波音频，再由同一个统一时间线同时生成：

- FFmpeg 预览视频
- 剪映 UI 自动化导入包

默认测试不会操作剪映桌面。真实剪映 UI 验收必须显式设置：

```powershell
$env:VIDEO_AGENT_RUN_JIANYING_UI_E2E = "1"
$env:VIDEO_AGENT_JIANYING_E2E_PROJECT = "专用测试草稿名称"
uv run pytest -m jianying_ui tests/e2e/test_jianying_ui_opt_in.py -q
```

该测试会清空并覆盖当前打开的目标测试草稿，运行期间必须保持 Windows 解锁。
