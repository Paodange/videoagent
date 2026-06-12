from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from urllib.request import Request

import pytest

from video_agent.adapters.models.faster_whisper import FasterWhisperConfig, FasterWhisperTranscriber
from video_agent.adapters.models.vision import (
    OpenAICompatibleVisualAnalyzer,
    VisualAnalyzerConfig,
)
from video_agent.analysis.interfaces import AnalysisAdapterError, CapabilityUnavailableError


class _FakeResponse:
    """模拟 urllib 返回的上下文管理响应。"""

    def __init__(self, content: str) -> None:
        """初始化假响应。

        参数:
            content: OpenAI-compatible 消息内容。
        """
        self._body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()

    def __enter__(self) -> _FakeResponse:
        """进入假响应上下文。

        返回:
            当前假响应。
        """
        return self

    def __exit__(self, *args) -> None:
        """退出假响应上下文。

        参数:
            args: 上下文管理器传入的异常信息。
        """

    def read(self) -> bytes:
        """读取假响应内容。

        返回:
            编码后的 OpenAI-compatible 响应。
        """
        return self._body


def test_optional_adapter_configs_require_explicit_independent_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证转录和视觉配置必须显式提供，且视觉不复用文本模型配置。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_MODEL_BASE_URL", "https://text.invalid/v1")
    monkeypatch.setenv("VIDEO_AGENT_MODEL", "text-model")
    assert FasterWhisperConfig.from_env() is None
    assert VisualAnalyzerConfig.from_env() is None

    monkeypatch.setenv("VIDEO_AGENT_WHISPER_MODEL", "local-whisper")
    monkeypatch.setenv("VIDEO_AGENT_WHISPER_DEVICE", "cpu")
    monkeypatch.setenv("VIDEO_AGENT_WHISPER_COMPUTE_TYPE", "int8")
    monkeypatch.setenv("VIDEO_AGENT_VISION_BASE_URL", "https://vision.invalid/v1")
    monkeypatch.setenv("VIDEO_AGENT_VISION_MODEL", "vision-model")

    assert FasterWhisperConfig.from_env() == FasterWhisperConfig("local-whisper", "cpu", "int8")
    assert VisualAnalyzerConfig.from_env() == VisualAnalyzerConfig(
        "https://vision.invalid/v1", "vision-model"
    )


def test_faster_whisper_transcriber_uses_injected_model_without_import_or_download(
    tmp_path: Path,
) -> None:
    """验证 Faster Whisper 可配置模型与设备并使用纯假模型完成转录。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    media = tmp_path / "audio.wav"
    media.write_bytes(b"fake")
    calls: list[tuple] = []

    class _FakeModel:
        """提供不会访问网络的假 Faster Whisper 模型。"""

        def transcribe(self, path: str):
            """返回假转录片段。

            参数:
                path: 待转录媒体路径。

            返回:
                假片段迭代器和空元数据。
            """
            calls.append(("transcribe", path))
            return iter([SimpleNamespace(start=0.1, end=1.2, text=" 你好 ", avg_logprob=0)]), {}

    def factory(model_name: str, **kwargs):
        """构造假模型并记录配置。

        参数:
            model_name: 请求的模型名称。
            kwargs: 请求的设备和计算精度配置。

        返回:
            假 Faster Whisper 模型。
        """
        calls.append(("factory", model_name, kwargs))
        return _FakeModel()

    spans = FasterWhisperTranscriber(
        "fake-model", device="cpu", compute_type="int8", model_factory=factory
    ).transcribe(media)

    assert spans[0].model_dump() == {
        "start_ms": 100,
        "end_ms": 1200,
        "text": "你好",
        "confidence": 1.0,
    }
    assert calls[0] == ("factory", "fake-model", {"device": "cpu", "compute_type": "int8"})


def test_faster_whisper_reports_missing_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证缺少可选依赖时明确报告能力不可用。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    media = tmp_path / "audio.wav"
    media.write_bytes(b"fake")

    def fail_import(name: str):
        """模拟可选依赖未安装。

        参数:
            name: 请求导入的模块名。

        异常:
            ImportError: 始终抛出以模拟依赖缺失。
        """
        raise ImportError(name)

    monkeypatch.setattr(
        "video_agent.adapters.models.faster_whisper.importlib.import_module", fail_import
    )

    with pytest.raises(CapabilityUnavailableError, match="faster-whisper"):
        FasterWhisperTranscriber().transcribe(media)


def test_faster_whisper_converts_execution_failure(tmp_path: Path) -> None:
    """验证转录执行失败转换为明确领域错误。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    media = tmp_path / "audio.wav"
    media.write_bytes(b"fake")

    def fail_factory(*args, **kwargs):
        """模拟模型加载失败。

        参数:
            args: 模型位置参数。
            kwargs: 模型关键字参数。

        异常:
            RuntimeError: 始终抛出以模拟加载失败。
        """
        raise RuntimeError("load failed")

    with pytest.raises(AnalysisAdapterError, match="Faster Whisper 转录失败"):
        FasterWhisperTranscriber(model_factory=fail_factory).transcribe(media)


def test_visual_analyzer_sends_data_url_and_parses_strict_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证视觉适配器发送 data URL 并解析严格观察结果。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    received: list[Request] = []
    content = json.dumps(
        {
            "summary": "海边日落",
            "tags": [{"name": "日落", "source": "vision-model", "confidence": 0.95}],
            "confidence": 0.9,
        }
    )

    def fake_urlopen(request: Request, timeout: float):
        """模拟视觉模型 HTTP 调用。

        参数:
            request: 适配器构造的 HTTP 请求。
            timeout: 请求超时时间。

        返回:
            假 OpenAI-compatible 响应。
        """
        received.append(request)
        assert timeout == 5
        return _FakeResponse(content)

    monkeypatch.setattr("video_agent.adapters.models.vision.urlopen", fake_urlopen)
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision", "secret", 5)
    )

    result = analyzer.analyze_keyframe(b"jpeg", "image/jpeg")

    payload = json.loads(received[0].data)
    image_url = payload["messages"][1]["content"][1]["image_url"]["url"]
    assert image_url.startswith("data:image/jpeg;base64,")
    assert received[0].get_header("Authorization") == "Bearer secret"
    assert result.tags[0].source == "vision-model"


def test_visual_analyzer_accepts_bare_base64(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证视觉适配器支持裸 base64 关键帧。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    content = '{"summary":"场景","tags":[],"confidence":0.5}'
    requests: list[Request] = []

    def fake_urlopen(request: Request, timeout: float):
        """模拟视觉模型并记录请求。

        参数:
            request: 适配器构造的 HTTP 请求。
            timeout: 请求超时时间。

        返回:
            假 OpenAI-compatible 响应。
        """
        requests.append(request)
        return _FakeResponse(content)

    monkeypatch.setattr("video_agent.adapters.models.vision.urlopen", fake_urlopen)
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )

    analyzer.analyze_keyframe("aW1hZ2U=", "image/png")

    payload = json.loads(requests[0].data)
    assert payload["messages"][1]["content"][1]["image_url"]["url"] == (
        "data:image/png;base64,aW1hZ2U="
    )


@pytest.mark.parametrize(
    "content",
    [
        '{"summary":"场景","tags":[],"confidence":0.5,"path":"secret.jpg"}',
        '{"summary":"场景","tags":[{"name":"人物","confidence":0.8}],"confidence":0.5}',
        '{"summary":"场景","tags":[{"name":"人物","source":"model","confidence":2}],"confidence":0.5}',
    ],
)
def test_visual_analyzer_rejects_non_protocol_results(
    monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    """验证视觉适配器拒绝路径、缺失来源和非法置信度。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
        content: 假模型返回的消息内容。
    """
    monkeypatch.setattr(
        "video_agent.adapters.models.vision.urlopen",
        lambda request, timeout: _FakeResponse(content),
    )
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )

    with pytest.raises(AnalysisAdapterError, match="结构化 JSON"):
        analyzer.analyze_keyframe("data:image/png;base64,aW1hZ2U=")


def test_visual_analyzer_is_unavailable_by_default_and_rejects_paths() -> None:
    """验证视觉能力默认不可用且已配置适配器也拒绝文件路径。"""
    with pytest.raises(CapabilityUnavailableError, match="未配置"):
        OpenAICompatibleVisualAnalyzer().analyze_keyframe(b"image")

    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )
    with pytest.raises(AnalysisAdapterError, match="不接受文件路径"):
        analyzer.analyze_keyframe("C:/private/keyframe.jpg")


def test_visual_analyzer_sends_multi_image_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证多图输入构造包含多个 image_url 的用户消息并解析结构化字段。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    received: list[Request] = []
    content = json.dumps(
        {
            "summary": "人物站起来走向窗边",
            "tags": [],
            "confidence": 0.85,
            "shot_size": "medium",
            "emotion": "calm",
            "color_mood": "warm",
            "camera_movement": "static",
            "scene_type": "indoor",
        }
    )

    def fake_urlopen(request: Request, timeout: float):
        """模拟视觉模型 HTTP 调用并记录请求。

        参数:
            request: 适配器构造的 HTTP 请求。
            timeout: 请求超时时间。

        返回:
            假 OpenAI-compatible 响应。
        """
        received.append(request)
        return _FakeResponse(content)

    monkeypatch.setattr("video_agent.adapters.models.vision.urlopen", fake_urlopen)
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )

    result = analyzer.analyze_keyframe([b"frame1", b"frame2", b"frame3"])

    payload = json.loads(received[0].data)
    user_content = payload["messages"][1]["content"]
    assert user_content[0] == {"type": "text", "text": "按时序分析这组关键帧。"}
    image_items = [item for item in user_content if item.get("type") == "image_url"]
    assert len(image_items) == 3
    assert result.shot_size == "medium"
    assert result.emotion == "calm"
    assert result.color_mood == "warm"
    assert result.camera_movement == "static"
    assert result.scene_type == "indoor"


def test_visual_analyzer_structured_fields_default_to_none_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证旧格式响应（无结构化字段）向后兼容，新字段默认为 None。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    content = json.dumps({"summary": "海边日落", "tags": [], "confidence": 0.9})
    monkeypatch.setattr(
        "video_agent.adapters.models.vision.urlopen",
        lambda r, timeout: _FakeResponse(content),
    )
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )

    result = analyzer.analyze_keyframe(b"frame")

    assert result.shot_size is None
    assert result.emotion is None
    assert result.color_mood is None
    assert result.camera_movement is None
    assert result.scene_type is None


def test_visual_analyzer_rejects_empty_frame_list() -> None:
    """验证空列表输入抛出明确的领域错误。"""
    analyzer = OpenAICompatibleVisualAnalyzer(
        VisualAnalyzerConfig("https://example.invalid/v1", "vision")
    )
    with pytest.raises(AnalysisAdapterError, match="不能为空"):
        analyzer.analyze_keyframe([])
