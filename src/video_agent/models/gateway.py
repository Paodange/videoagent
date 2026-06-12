from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ModelGatewayError(RuntimeError):
    """表示模型调用或模型结果不符合语义选材协议。"""


@dataclass(frozen=True)
class ModelGatewayConfig:
    """描述 OpenAI-compatible 模型网关配置。"""

    base_url: str
    model: str
    api_key: str | None = None
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> ModelGatewayConfig | None:
        """从环境变量读取模型网关配置。

        返回:
            配置完整时返回模型网关配置；未配置基础 URL 或模型名时返回空值。

        异常:
            ValueError: 超时时间不是正数时抛出。
        """
        base_url = os.environ.get("VIDEO_AGENT_MODEL_BASE_URL", "").strip()
        model = os.environ.get("VIDEO_AGENT_MODEL", "").strip()
        if not base_url or not model:
            return None
        timeout = float(os.environ.get("VIDEO_AGENT_MODEL_TIMEOUT_SECONDS", "30"))
        if timeout <= 0:
            raise ValueError("VIDEO_AGENT_MODEL_TIMEOUT_SECONDS 必须大于零")
        return cls(
            base_url=base_url,
            model=model,
            api_key=os.environ.get("VIDEO_AGENT_MODEL_API_KEY") or None,
            timeout_seconds=timeout,
        )


class OpenAICompatibleModelGateway:
    """通过 OpenAI-compatible Chat Completions 接口执行结构化模型调用。"""

    def __init__(self, config: ModelGatewayConfig) -> None:
        """初始化模型网关。

        参数:
            config: 模型网关连接配置。
        """
        self._config = config

    def rank_materials(self, requirement: str, candidates: list[dict[str, Any]]) -> list[dict]:
        """请求模型对全部候选素材进行语义排序。

        参数:
            requirement: 用户的自然语言剪辑需求。
            candidates: 含稳定候选 ID、路径、技术元数据及可选分析字段的候选列表。

        返回:
            严格校验后的排序项，每项仅包含 `id`、`score` 和 `reason`。

        异常:
            ModelGatewayError: HTTP 调用失败、响应非 JSON 或排序结果不符合协议时抛出。
        """
        candidate_ids = [candidate["id"] for candidate in candidates]
        payload = {
            "model": self._config.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是视频素材语义排序器。仅返回 JSON 对象，格式为 "
                        '{"rankings":[{"id":"candidate-0001","score":0,"reason":"理由"}]}。'
                        "必须恰好包含每个候选 ID 一次，按相关性从高到低排序；"
                        "score 必须是 0 到 100 的有限数字；不得返回路径或其他字段。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"requirement": requirement, "candidates": candidates},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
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
            content = body["choices"][0]["message"]["content"]
            result = json.loads(content)
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise ModelGatewayError(f"模型 HTTP 调用失败: {error}") from error
        except (UnicodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
            raise ModelGatewayError("模型响应不是有效的结构化 JSON") from error
        return _validate_rankings(result, candidate_ids)

    def _endpoint(self) -> str:
        """生成 Chat Completions 接口地址。

        返回:
            基于配置基础 URL 生成的接口地址。
        """
        base_url = self._config.base_url.rstrip("/")
        if base_url.endswith("/chat/completions"):
            return base_url
        return f"{base_url}/chat/completions"


def _validate_rankings(result: Any, candidate_ids: list[str]) -> list[dict]:
    """严格校验模型返回的素材排序。

    参数:
        result: 已解析的模型 JSON 内容。
        candidate_ids: 服务端发给模型的完整候选 ID 列表。

    返回:
        通过校验的排序项。

    异常:
        ModelGatewayError: 结果结构、候选 ID、分数或理由不符合协议时抛出。
    """
    if not isinstance(result, dict) or set(result) != {"rankings"}:
        raise ModelGatewayError("模型结果必须是仅包含 rankings 的 JSON 对象")
    rankings = result["rankings"]
    if not isinstance(rankings, list):
        raise ModelGatewayError("模型结果 rankings 必须是数组")
    seen: set[str] = set()
    previous_score = math.inf
    for item in rankings:
        if not isinstance(item, dict) or set(item) != {"id", "score", "reason"}:
            raise ModelGatewayError("每个模型排序项必须仅包含 id、score 和 reason")
        candidate_id, score, reason = item["id"], item["score"], item["reason"]
        if candidate_id not in candidate_ids:
            raise ModelGatewayError(f"模型返回未知候选 ID: {candidate_id}")
        if candidate_id in seen:
            raise ModelGatewayError(f"模型重复返回候选 ID: {candidate_id}")
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
            or not 0 <= score <= 100
        ):
            raise ModelGatewayError(f"模型返回非法 score: {score}")
        if not isinstance(reason, str) or not reason.strip():
            raise ModelGatewayError("模型返回的 reason 必须是非空字符串")
        if score > previous_score:
            raise ModelGatewayError("模型排序必须按 score 从高到低排列")
        seen.add(candidate_id)
        previous_score = score
    missing = set(candidate_ids) - seen
    if missing:
        raise ModelGatewayError(f"模型遗漏候选 ID: {', '.join(sorted(missing))}")
    return rankings
