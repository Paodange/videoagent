from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"
FUN_ASR_MODELS = {
    "fun-asr",
    "fun-asr-2025-11-07",
}


class FunAsrDemoError(RuntimeError):
    """表示阿里云 Fun-ASR DEMO 调用失败。"""


@dataclass(frozen=True)
class FunAsrDemoConfig:
    """描述阿里云 Fun-ASR DEMO 连接配置。"""

    api_key: str
    base_url: str = DASHSCOPE_BASE_URL
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> FunAsrDemoConfig:
        """从环境变量读取阿里云 Fun-ASR DEMO 配置。

        返回:
            可直接用于 DEMO 调用的阿里云配置。

        异常:
            FunAsrDemoError: API Key 缺失或超时时间非法时抛出。
        """
        api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        if not api_key:
            raise FunAsrDemoError("请配置百炼通用按量付费 DASHSCOPE_API_KEY")
        try:
            timeout = float(os.environ.get("SUPERAGENT_DASHSCOPE_TIMEOUT_SECONDS", "30"))
        except ValueError as error:
            raise FunAsrDemoError(
                "SUPERAGENT_DASHSCOPE_TIMEOUT_SECONDS 必须是数字"
            ) from error
        if timeout <= 0:
            raise FunAsrDemoError("SUPERAGENT_DASHSCOPE_TIMEOUT_SECONDS 必须大于 0")
        return cls(
            api_key=api_key,
            base_url=os.environ.get("SUPERAGENT_DASHSCOPE_BASE_URL", DASHSCOPE_BASE_URL),
            timeout_seconds=timeout,
        )


class FunAsrDemoClient:
    """通过阿里云百炼 Fun-ASR 验证普通话单人口播文件转写链路。"""

    def __init__(self, config: FunAsrDemoConfig, opener: Any = urlopen) -> None:
        """初始化 Fun-ASR DEMO 客户端。

        参数:
            config: 阿里云百炼连接配置。
            opener: 测试时注入的 HTTP 打开函数。
        """
        self._config = config
        self._opener = opener

    def submit(
        self,
        file_url: str,
        model: str = "fun-asr",
    ) -> dict:
        """提交普通话单人口播音视频文件转写任务。

        参数:
            file_url: 公网可访问的 HTTP/HTTPS 音视频文件 URL。
            model: Fun-ASR 模型 ID。

        返回:
            包含异步任务 ID 的提交响应。

        异常:
            FunAsrDemoError: URL、模型或接口调用不合法时抛出。
        """
        _require_http_url(file_url, "file_url")
        if model not in FUN_ASR_MODELS:
            raise FunAsrDemoError(
                f"model 只能是：{', '.join(sorted(FUN_ASR_MODELS))}"
            )
        return self._request_json(
            Request(
                f"{self._config.base_url.rstrip('/')}/services/audio/asr/transcription",
                data=json.dumps(
                    {
                        "model": model,
                        "input": {"file_urls": [file_url]},
                        "parameters": {
                            "channel_id": [0],
                            "language_hints": ["zh"],
                        },
                    },
                    ensure_ascii=False,
                ).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {self._config.api_key}",
                    "Content-Type": "application/json",
                    "X-DashScope-Async": "enable",
                },
                method="POST",
            )
        )

    def query_task(self, task_id: str) -> dict:
        """查询 Fun-ASR 异步任务状态。

        参数:
            task_id: 提交任务时返回的任务 ID。

        返回:
            阿里云任务查询接口返回的 JSON 对象。

        异常:
            FunAsrDemoError: 任务 ID 为空或接口调用失败时抛出。
        """
        normalized = task_id.strip()
        if not normalized:
            raise FunAsrDemoError("task_id 不能为空")
        return self._request_json(
            Request(
                f"{self._config.base_url.rstrip('/')}/tasks/{normalized}",
                headers={"Authorization": f"Bearer {self._config.api_key}"},
                method="GET",
            )
        )

    def download_transcription(self, transcription_url: str) -> dict:
        """下载 Fun-ASR 完整转写结果。

        参数:
            transcription_url: 查询任务成功后返回的临时结果 URL。

        返回:
            包含全文、分句及时间戳的转写 JSON。

        异常:
            FunAsrDemoError: 结果 URL 不合法或下载失败时抛出。
        """
        _require_http_url(transcription_url, "transcription_url")
        return self._request_json(Request(transcription_url, method="GET"))

    def _request_json(self, request: Request) -> dict:
        """执行 HTTP 请求并解析 JSON。

        参数:
            request: 已构造的 HTTP 请求。

        返回:
            已解析的 JSON 对象。

        异常:
            FunAsrDemoError: HTTP、网络或 JSON 解析失败时抛出。
        """
        try:
            with self._opener(request, timeout=self._config.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            # 百炼错误响应通常包含可直接定位鉴权或参数问题的 JSON。
            detail = error.read().decode("utf-8", errors="replace")
            raise FunAsrDemoError(
                f"阿里云 Fun-ASR HTTP 调用失败: HTTP {error.code} {detail}"
            ) from error
        except (URLError, TimeoutError, OSError) as error:
            raise FunAsrDemoError(f"阿里云 Fun-ASR HTTP 调用失败: {error}") from error
        except (UnicodeError, json.JSONDecodeError) as error:
            raise FunAsrDemoError("阿里云 Fun-ASR 响应不是有效 JSON") from error


def find_transcription_url(task_result: dict) -> str | None:
    """从任务查询响应中提取成功子任务的转写结果 URL。

    参数:
        task_result: Fun-ASR 任务查询响应。

    返回:
        第一个成功子任务的转写结果 URL；任务未成功时返回 `None`。
    """
    for result in task_result.get("output", {}).get("results", []):
        if result.get("subtask_status") == "SUCCEEDED" and result.get(
            "transcription_url"
        ):
            return str(result["transcription_url"])
    return None


def _require_http_url(value: str, name: str) -> None:
    """校验 DEMO 输入必须是公网 HTTP/HTTPS URL。

    参数:
        value: 待校验 URL。
        name: 参数名称。

    异常:
        FunAsrDemoError: URL 为空或不是 HTTP/HTTPS 时抛出。
    """
    if not value.strip().startswith(("http://", "https://")):
        raise FunAsrDemoError(f"{name} 必须是公网 HTTP/HTTPS URL，暂不支持本地文件")
