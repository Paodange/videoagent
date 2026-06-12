"""提供可选模型能力的具体适配器。"""

from video_agent.adapters.models.faster_whisper import FasterWhisperConfig, FasterWhisperTranscriber
from video_agent.adapters.models.vision import (
    OpenAICompatibleVisualAnalyzer,
    VisualAnalyzerConfig,
)

__all__ = [
    "FasterWhisperTranscriber",
    "FasterWhisperConfig",
    "OpenAICompatibleVisualAnalyzer",
    "VisualAnalyzerConfig",
]
