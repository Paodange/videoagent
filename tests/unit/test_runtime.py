from pathlib import Path
import json
import os
from unittest.mock import MagicMock

from video_agent.runtime import (
    DesktopConfig,
    apply_desktop_environment,
    load_desktop_config,
    resolve_executable,
    resolve_whisper_model,
    save_desktop_config,
)
from video_agent.setup_wizard import (
    BAILIAN_PROVIDER,
    MIMO_PROVIDER,
    build_desktop_config,
    configured_whisper_model,
    provider_defaults,
    test_cloud_connection as check_cloud_connection,
)


def test_bailian_wizard_config_enables_separate_text_and_visual_models() -> None:
    """验证百炼预设同时配置文本排序与视觉分析模型。"""
    config = build_desktop_config(
        "C:/materials",
        "C:/output",
        "",
        BAILIAN_PROVIDER,
        "secret",
        "标准识别（推荐，约 500MB）",
    )

    assert config.mode == "cloud_model"
    assert config.model == "qwen-plus"
    assert config.vision_model == "qwen-vl-plus"
    assert config.whisper_model == "small"
    assert provider_defaults(BAILIAN_PROVIDER)["base_url"]


def test_mimo_wizard_config_uses_multimodal_model() -> None:
    """验证小米 MiMo 预设同时配置文本与视觉分析模型。"""
    config = build_desktop_config(
        "C:/materials",
        "C:/output",
        "C:/finished",
        MIMO_PROVIDER,
        "secret",
        "暂不启用",
    )

    assert config.provider == "mimo"
    assert config.finished_videos_dir == Path("C:/finished")
    assert config.model_base_url == "https://api.xiaomimimo.com/v1"
    assert config.model == "mimo-v2.5-pro"
    assert config.vision_model == "mimo-v2.5-pro"
    assert config.allow_remote_visual_analysis is True


def test_mimo_connection_uses_official_endpoint_and_model(monkeypatch) -> None:
    """验证小米 MiMo 连接测试请求官方端点及预设模型。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    response = MagicMock()
    response.read.return_value = b'{"choices":[{"message":{"content":"OK"}}]}'
    response.__enter__.return_value = response
    captured = {}

    def fake_urlopen(request, timeout):
        """记录连接测试请求并返回模拟响应。

        参数:
            request: 待发送的 HTTP 请求。
            timeout: 请求超时秒数。

        返回:
            可用作上下文管理器的模拟响应。
        """
        captured["request"] = request
        captured["timeout"] = timeout
        return response

    monkeypatch.setattr("video_agent.setup_wizard.urllib.request.urlopen", fake_urlopen)

    assert check_cloud_connection(MIMO_PROVIDER, "secret") == "连接成功，可以使用云端素材理解。"
    request = captured["request"]
    assert request.full_url == "https://api.xiaomimimo.com/v1/chat/completions"
    assert json.loads(request.data)["model"] == "mimo-v2.5-pro"
    assert captured["timeout"] == 20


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
        finished_videos_dir=tmp_path / "finished",
        mode="offline",
        whisper_model="small",
    )
    config.finished_videos_dir.mkdir()

    names = (
        "VIDEO_AGENT_DATA_DIR",
        "VIDEO_AGENT_CONFIG",
        "VIDEO_AGENT_TRIAL_CONFIG",
        "VIDEO_AGENT_MODEL_BASE_URL",
        "VIDEO_AGENT_MODEL_API_KEY",
        "VIDEO_AGENT_MODEL",
        "VIDEO_AGENT_VISION_BASE_URL",
        "VIDEO_AGENT_VISION_API_KEY",
        "VIDEO_AGENT_VISION_MODEL",
        "VIDEO_AGENT_WHISPER_MODEL",
        "VIDEO_AGENT_REQUIRE_AI_NARRATIVE",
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
        assert loaded.finished_videos_dir == (tmp_path / "finished").resolve()
        trial = json.loads((local / "SuperAgent" / "trial.json").read_text(encoding="utf-8"))
        assert str((tmp_path / "finished").resolve()) in trial["allowed_material_roots"]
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


def test_resolve_whisper_model_prefers_portable_bundle(
    tmp_path: Path, monkeypatch
) -> None:
    """验证便携包内置模型优先于需要联网解析的模型名称。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    executable = tmp_path / "portable"
    model_dir = executable / "models" / "whisper" / "small"
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").touch()
    monkeypatch.setattr("video_agent.runtime.executable_dir", lambda: executable)

    assert resolve_whisper_model("small") == str(model_dir.resolve())


def test_resolve_whisper_model_keeps_remote_name_without_local_copy(
    tmp_path: Path, monkeypatch
) -> None:
    """验证未携带本地模型时仍保留原名称以兼容开发环境自动下载。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setattr("video_agent.runtime.executable_dir", lambda: tmp_path / "app")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    assert resolve_whisper_model("small") == "small"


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
