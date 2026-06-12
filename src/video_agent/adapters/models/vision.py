from __future__ import annotations

import base64
import binascii
import json
import os
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from video_agent.analysis.interfaces import (
    AnalysisAdapterError,
    CapabilityUnavailableError,
    VisualObservation,
)


@dataclass(frozen=True)
class VisualAnalyzerConfig:
    """描述 OpenAI-compatible 视觉分析网关配置。"""

    base_url: str
    model: str
    api_key: str | None = None
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> VisualAnalyzerConfig | None:
        """从独立视觉模型环境变量读取配置。

        返回:
            基础地址和模型均已配置时返回视觉配置，否则返回空值。

        异常:
            ValueError: 超时时间不是有效数字时抛出。
        """
        base_url = os.environ.get("VIDEO_AGENT_VISION_BASE_URL", "").strip()
        model = os.environ.get("VIDEO_AGENT_VISION_MODEL", "").strip()
        if not base_url or not model:
            return None
        return cls(
            base_url=base_url,
            model=model,
            api_key=os.environ.get("VIDEO_AGENT_VISION_API_KEY") or None,
            timeout_seconds=float(os.environ.get("VIDEO_AGENT_VISION_TIMEOUT_SECONDS", "30")),
        )


class OpenAICompatibleVisualAnalyzer:
    """通过可选 OpenAI-compatible 网关分析关键帧。"""

    def __init__(self, config: VisualAnalyzerConfig | None = None) -> None:
        """初始化视觉分析适配器。

        参数:
            config: 网关配置；为空时该能力明确不可用。
        """
        self._config = config

    def analyze_keyframe(
        self, keyframe: bytes | str, media_type: str = "image/jpeg"
    ) -> VisualObservation:
        """发送关键帧并严格解析视觉观察结果。

        参数:
            keyframe: 图片原始字节、base64 字符串或图片 data URL，不接受文件路径。
            media_type: 原始字节或裸 base64 字符串对应的图片 MIME 类型。

        返回:
            仅包含摘要、标签和置信度的标准化视觉观察。

        异常:
            CapabilityUnavailableError: 网关未配置时抛出。
            AnalysisAdapterError: 输入、HTTP 调用或模型结果不符合协议时抛出。
        """
        if self._config is None:
            raise CapabilityUnavailableError("视觉分析能力未配置")
        image_url = _image_data_url(keyframe, media_type)
        payload = {
            "model": self._config.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "仅返回 JSON 对象，且顶层只能包含 summary、tags、confidence。"
                        "tags 中每项只能包含 name、source、confidence；"
                        "source 必须说明标签来源，所有 confidence 必须为 0 到 1。"
                        "不得返回文件路径或其他字段。"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "分析这张关键帧。"},
                        {"type": "image_url", "image_url": {"url": image_url}},
                    ],
                },
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"
        request = Request(
            self._endpoint(),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._config.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
            result = json.loads(body["choices"][0]["message"]["content"])
            return VisualObservation.model_validate(result)
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise AnalysisAdapterError(f"视觉模型 HTTP 调用失败: {error}") from error
        except (
            UnicodeError,
            json.JSONDecodeError,
            KeyError,
            IndexError,
            TypeError,
            ValidationError,
        ) as error:
            raise AnalysisAdapterError("视觉模型响应不是符合协议的结构化 JSON") from error

    def _endpoint(self) -> str:
        """生成 Chat Completions 接口地址。

        返回:
            基于配置基础 URL 生成的接口地址。
        """
        assert self._config is not None
        base_url = self._config.base_url.rstrip("/")
        if base_url.endswith("/chat/completions"):
            return base_url
        return f"{base_url}/chat/completions"


def _image_data_url(keyframe: bytes | str, media_type: str) -> str:
    """将可信图片输入标准化为 data URL。

    参数:
        keyframe: 图片原始字节、裸 base64 字符串或现成的图片 data URL。
        media_type: 原始字节或裸 base64 字符串对应的图片 MIME 类型。

    返回:
        可发送给视觉模型的图片 data URL。

    异常:
        AnalysisAdapterError: 输入为空、不是图片、不是有效 base64 data URL 或疑似路径时抛出。
    """
    if isinstance(keyframe, bytes):
        if not keyframe or not media_type.startswith("image/"):
            raise AnalysisAdapterError("关键帧字节不能为空且 media_type 必须是图片类型")
        encoded = base64.b64encode(keyframe).decode("ascii")
        return f"data:{media_type};base64,{encoded}"
    if not isinstance(keyframe, str):
        raise AnalysisAdapterError("关键帧必须是图片字节、base64 字符串或图片 data URL")
    if not keyframe.startswith("data:image/"):
        try:
            base64.b64decode(keyframe, validate=True)
        except binascii.Error as error:
            raise AnalysisAdapterError("关键帧字符串必须是 base64 数据，不接受文件路径") from error
        if not keyframe or not media_type.startswith("image/"):
            raise AnalysisAdapterError("关键帧 base64 不能为空且 media_type 必须是图片类型")
        return f"data:{media_type};base64,{keyframe}"
    try:
        header, encoded = keyframe.split(",", 1)
        if not header.endswith(";base64") or not encoded:
            raise ValueError
        base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise AnalysisAdapterError("关键帧 data URL 必须包含有效 base64 图片数据") from error
    return keyframe
