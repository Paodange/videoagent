from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"


class LivePortraitDemoError(RuntimeError):
    """表示阿里云 LivePortrait DEMO 调用失败。"""


@dataclass(frozen=True)
class LivePortraitDemoConfig:
    """描述阿里云 LivePortrait DEMO 连接配置。"""

    api_key: str
    base_url: str = DASHSCOPE_BASE_URL
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> LivePortraitDemoConfig:
        """从环境变量读取阿里云 LivePortrait DEMO 配置。

        返回:
            可直接用于 DEMO 调用的阿里云配置。

        异常:
            LivePortraitDemoError: API Key 缺失或超时时间非法时抛出。
        """
        api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        if not api_key:
            raise LivePortraitDemoError("请配置 DASHSCOPE_API_KEY")
        timeout = float(os.environ.get("SUPERAGENT_DASHSCOPE_TIMEOUT_SECONDS", "30"))
        if timeout <= 0:
            raise LivePortraitDemoError("SUPERAGENT_DASHSCOPE_TIMEOUT_SECONDS 必须大于 0")
        return cls(
            api_key=api_key,
            base_url=os.environ.get("SUPERAGENT_DASHSCOPE_BASE_URL", DASHSCOPE_BASE_URL),
            timeout_seconds=timeout,
        )


class LivePortraitDemoClient:
    """通过阿里云百炼 LivePortrait 验证口播数字人链路。"""

    def __init__(self, config: LivePortraitDemoConfig, opener: Any = urlopen) -> None:
        """初始化 LivePortrait DEMO 客户端。

        参数:
            config: 阿里云百炼连接配置。
            opener: 测试时注入的 HTTP 打开函数。
        """
        self._config = config
        self._opener = opener

    def detect_image(self, image_url: str) -> dict:
        """检测人物头像图片是否符合 LivePortrait 输入规范。

        参数:
            image_url: 可公网访问的 HTTP/HTTPS 人像图片 URL。

        返回:
            阿里云检测接口返回的 JSON 对象。

        异常:
            LivePortraitDemoError: 图片 URL 为空、本地路径或接口调用失败时抛出。
        """
        _require_http_url(image_url, "image_url")
        return self._post(
            "/services/aigc/image2video/face-detect",
            {"model": "liveportrait-detect", "input": {"image_url": image_url}},
            async_task=False,
        )

    def submit_video(
        self,
        image_url: str,
        audio_url: str,
        template_id: str = "calm",
    ) -> dict:
        """提交头像口播视频生成任务。

        参数:
            image_url: 已通过检测的人像图片公网 URL。
            audio_url: 包含清晰人声的音频公网 URL。
            template_id: 动作模板，可选 `normal`、`calm` 或 `active`。

        返回:
            包含异步任务 ID 的提交响应。

        异常:
            LivePortraitDemoError: URL 或模板不合法、接口调用失败时抛出。
        """
        _require_http_url(image_url, "image_url")
        _require_http_url(audio_url, "audio_url")
        if template_id not in {"normal", "calm", "active"}:
            raise LivePortraitDemoError("template_id 只能是 normal、calm 或 active")
        return self._post(
            "/services/aigc/image2video/video-synthesis/",
            {
                "model": "liveportrait",
                "input": {"image_url": image_url, "audio_url": audio_url},
                "parameters": {
                    "template_id": template_id,
                    "eye_move_freq": 0.4,
                    "video_fps": 24,
                    "mouth_move_strength": 1,
                    "paste_back": True,
                    "head_move_strength": 0.5,
                },
            },
            async_task=True,
        )

    def query_task(self, task_id: str) -> dict:
        """查询 LivePortrait 异步任务结果。

        参数:
            task_id: 提交任务时返回的任务 ID。

        返回:
            阿里云任务查询接口返回的 JSON 对象。

        异常:
            LivePortraitDemoError: 任务 ID 为空或接口调用失败时抛出。
        """
        if not task_id.strip():
            raise LivePortraitDemoError("task_id 不能为空")
        request = Request(
            f"{self._config.base_url.rstrip('/')}/tasks/{task_id.strip()}",
            headers={"Authorization": f"Bearer {self._config.api_key}"},
            method="GET",
        )
        return self._open_json(request)

    def _post(self, path: str, payload: dict, async_task: bool) -> dict:
        """发送阿里云 JSON POST 请求。

        参数:
            path: API 路径。
            payload: 请求体 JSON 对象。
            async_task: 是否添加异步任务请求头。

        返回:
            已解析的 JSON 响应。

        异常:
            LivePortraitDemoError: HTTP 或 JSON 解析失败时抛出。
        """
        headers = {
            "Authorization": f"Bearer {self._config.api_key}",
            "Content-Type": "application/json",
        }
        if async_task:
            headers["X-DashScope-Async"] = "enable"
        request = Request(
            f"{self._config.base_url.rstrip('/')}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        return self._open_json(request)

    def _open_json(self, request: Request) -> dict:
        """执行 HTTP 请求并解析 JSON。

        参数:
            request: 已构造的 HTTP 请求。

        返回:
            已解析的 JSON 对象。

        异常:
            LivePortraitDemoError: HTTP 或 JSON 解析失败时抛出。
        """
        try:
            with self._opener(request, timeout=self._config.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise LivePortraitDemoError(f"阿里云 LivePortrait HTTP 调用失败: {error}") from error
        except (UnicodeError, json.JSONDecodeError) as error:
            raise LivePortraitDemoError("阿里云 LivePortrait 响应不是有效 JSON") from error


def _require_http_url(value: str, name: str) -> None:
    """校验 DEMO 输入必须是公网 HTTP/HTTPS URL。

    参数:
        value: 待校验 URL。
        name: 参数名称。

    异常:
        LivePortraitDemoError: URL 为空或不是 HTTP/HTTPS 时抛出。
    """
    normalized = value.strip()
    if not normalized.startswith(("http://", "https://")):
        raise LivePortraitDemoError(f"{name} 必须是公网 HTTP/HTTPS URL，暂不支持本地文件")
