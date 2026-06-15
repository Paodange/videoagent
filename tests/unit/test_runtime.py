from pathlib import Path
import os

from video_agent.runtime import (
    DesktopConfig,
    apply_desktop_environment,
    load_desktop_config,
    resolve_executable,
    save_desktop_config,
)
from video_agent.setup_wizard import (
    build_desktop_config,
    configured_whisper_model,
    provider_defaults,
)


def test_bailian_wizard_config_enables_separate_text_and_visual_models() -> None:
    """验证百炼预设同时配置文本排序与视觉分析模型。"""
    config = build_desktop_config(
        "C:/materials",
        "C:/output",
        "阿里云百炼（推荐）",
        "secret",
        "标准识别（推荐，约 500MB）",
    )

    assert config.mode == "cloud_model"
    assert config.model == "qwen-plus"
    assert config.vision_model == "qwen-vl-plus"
    assert config.whisper_model == "small"
    assert provider_defaults("阿里云百炼（推荐）")["base_url"]


def test_desktop_config_roundtrip_and_environment(tmp_path: Path, monkeypatch) -> None:
    """验证桌面配置可保存、加载并映射到服务环境变量。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    config = DesktopConfig(
        materials_dir=tmp_path / "materials",
        output_dir=tmp_path / "output",
        mode="offline",
        whisper_model="small",
    )

    names = (
        "VIDEO_AGENT_DATA_DIR",
        "VIDEO_AGENT_CONFIG",
        "VIDEO_AGENT_TRIAL_CONFIG",
        "VIDEO_AGENT_WHISPER_MODEL",
    )
    previous = {name: os.environ.get(name) for name in names}
    try:
        for name in names:
            os.environ.pop(name, None)
        path = save_desktop_config(config)
        loaded = load_desktop_config(path)
        applied = apply_desktop_environment(loaded)

        assert applied is not None
        assert loaded.materials_dir.is_dir()
        assert loaded.output_dir.is_dir()
        assert Path(os.environ["VIDEO_AGENT_DATA_DIR"]) == local / "SuperAgent" / "data"
        assert os.environ["VIDEO_AGENT_WHISPER_MODEL"] == "small"
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def test_resolve_executable_falls_back_to_path(monkeypatch) -> None:
    """验证内置工具不存在时回退系统 PATH。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setattr("video_agent.runtime.shutil.which", lambda name: f"C:/tools/{name}.exe")

    assert resolve_executable("ffmpeg") == "C:/tools/ffmpeg.exe"


def test_configured_whisper_model_prefers_downloaded_local_model(
    tmp_path: Path, monkeypatch
) -> None:
    """验证首次向导优先使用已下载到用户目录的语音模型。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    model_dir = tmp_path / "SuperAgent" / "models" / "whisper" / "small"
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").touch()

    assert configured_whisper_model("small") == str(model_dir)
