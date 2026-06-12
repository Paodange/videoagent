from __future__ import annotations

import importlib
import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from video_agent.analysis.interfaces import (
    AnalysisAdapterError,
    CapabilityUnavailableError,
    TranscriptSpan,
)


@dataclass(frozen=True)
class FasterWhisperConfig:
    """描述显式启用的 Faster Whisper 配置。"""

    model_name: str
    device: str = "auto"
    compute_type: str = "default"

    @classmethod
    def from_env(cls) -> FasterWhisperConfig | None:
        """从环境变量读取转录配置。

        返回:
            配置了模型时返回转录配置，否则返回空值。
        """
        model_name = os.environ.get("VIDEO_AGENT_WHISPER_MODEL", "").strip()
        if not model_name:
            return None
        return cls(
            model_name=model_name,
            device=os.environ.get("VIDEO_AGENT_WHISPER_DEVICE", "auto").strip() or "auto",
            compute_type=(
                os.environ.get("VIDEO_AGENT_WHISPER_COMPUTE_TYPE", "default").strip()
                or "default"
            ),
        )


class FasterWhisperTranscriber:
    """通过可选 faster-whisper 依赖执行本地语音转录。"""

    def __init__(
        self,
        model_name: str = "small",
        device: str = "auto",
        compute_type: str = "default",
        model_factory: Callable[..., Any] | None = None,
    ) -> None:
        """初始化 Faster Whisper 转录适配器。

        参数:
            model_name: faster-whisper 使用的模型名称或本地模型目录。
            device: 模型运行设备，例如 `auto`、`cpu` 或 `cuda`。
            compute_type: 模型计算精度配置。
            model_factory: 测试或集成时注入的模型构造函数。
        """
        self._model_name = model_name
        self._device = device
        self._compute_type = compute_type
        self._model_factory = model_factory

    def transcribe(self, media_path: Path) -> list[TranscriptSpan]:
        """转录本地音视频文件并标准化片段。

        参数:
            media_path: 待转录的本地音视频文件路径。

        返回:
            按模型输出顺序生成的标准化转录片段。

        异常:
            CapabilityUnavailableError: 未安装 faster-whisper 时抛出。
            AnalysisAdapterError: 文件不存在、模型加载、转录或结果校验失败时抛出。
        """
        media_path = media_path.resolve()
        if not media_path.is_file():
            raise AnalysisAdapterError(f"待转录媒体文件不存在: {media_path}")
        try:
            factory = self._model_factory or importlib.import_module(
                "faster_whisper"
            ).WhisperModel
        except (ImportError, AttributeError) as error:
            raise CapabilityUnavailableError("未安装可选依赖 faster-whisper") from error
        try:
            model = factory(
                self._model_name, device=self._device, compute_type=self._compute_type
            )
            segments, _ = model.transcribe(str(media_path))
            return [
                TranscriptSpan(
                    start_ms=round(segment.start * 1000),
                    end_ms=round(segment.end * 1000),
                    text=segment.text.strip(),
                    confidence=_confidence(segment),
                )
                for segment in segments
            ]
        except Exception as error:
            raise AnalysisAdapterError(f"Faster Whisper 转录失败: {error}") from error


def _confidence(segment: Any) -> float | None:
    """从 Faster Whisper 片段推导标准化置信度。

    参数:
        segment: Faster Whisper 返回的片段对象。

    返回:
        可用时返回零到一之间的置信度，否则返回空值。
    """
    probability = getattr(segment, "avg_logprob", None)
    if probability is None:
        return None
    # avg_logprob 通常不大于零，将其转换到零到一的概率范围。
    return min(1.0, max(0.0, math.exp(probability)))
