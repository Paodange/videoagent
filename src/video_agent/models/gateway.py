from __future__ import annotations

import json
import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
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
    timeout_seconds: float = 120.0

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
        timeout = float(os.environ.get("VIDEO_AGENT_MODEL_TIMEOUT_SECONDS", "120"))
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

    def plan_narrative(
        self,
        requirement: str,
        target_duration_ms: int,
        candidates: list[dict[str, Any]],
        previous_passage_ids: list[str] | None = None,
        variation_index: int = 0,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict:
        """请求模型仅使用可信候选 ID 规划普通话口播叙事结构。

        参数:
            requirement: 用户的自然语言成片需求。
            target_duration_ms: 目标成片时长，单位毫秒。
            candidates: 仅含稳定 ID、原始台词、时长和安全元数据的候选列表。
            previous_passage_ids: 上一版方案已选择的可信候选ID。
            variation_index: 从零开始的方案序号，大于零时要求生成备选结构。
            progress_callback: 可选的安全模型流式进度接收函数。

        返回:
            严格校验后的叙事槽位、缺失职责和补拍建议。

        异常:
            ModelGatewayError: HTTP 调用失败或模型结果违反候选选择协议时抛出。
        """
        candidate_ids = [candidate["id"] for candidate in candidates]
        previous = previous_passage_ids or []
        if variation_index < 0:
            raise ValueError("variation_index 不能小于零")
        unknown_previous = set(previous) - set(candidate_ids)
        if unknown_previous:
            raise ValueError("previous_passage_ids 包含未知候选ID")
        system_content = (
            "你是普通话口播叙事规划器。只能选择用户消息中已有的候选 ID，"
            "不得返回或改写台词。仅返回 JSON 对象，先输出面向用户的summary字段，"
            "再输出slots、missing_roles、reshoot_suggestions。summary用一到三句话说明"
            "叙事组织思路，不得包含思维链。slots 每项只能包含 role、passage_id、"
            "reason；role 只能是 hook、background、point、explanation、example、"
            "conclusion、call_to_action。同一候选最多选择一次。variation_index大于零时，"
            "至少一半槽位必须使用previous_passage_ids之外的新候选。候选含material_id时，"
            "在不损害逻辑性的前提下避免单一素材承担全部槽位。"
        )
        has_unused_candidates = bool(set(candidate_ids) - set(previous))
        attempts = 3 if variation_index > 0 and has_unused_candidates else 1
        for attempt in range(attempts):
            request_content = {
                "requirement": requirement,
                "target_duration_ms": target_duration_ms,
                "candidates": candidates,
                "previous_passage_ids": previous,
                "variation_index": variation_index,
            }
            if attempt > 0:
                request_content["retry_reason"] = "上一响应与上一版重合超过50%，必须更换更多候选"
            request_json = (
                self._request_json_stream(
                    system_content,
                    request_content,
                    temperature=0.25 + attempt * 0.2,
                    progress_callback=progress_callback,
                    phase="narrative",
                    visible_field="summary",
                )
                if progress_callback is not None
                else self._request_json(
                    system_content,
                    request_content,
                    temperature=0.25 + attempt * 0.2,
                )
            )
            result = _validate_narrative_plan(
                request_json,
                candidate_ids,
            )
            selected_ids = [item["passage_id"] for item in result["slots"]]
            overlap = len(set(selected_ids) & set(previous))
            allowed_overlap = len(selected_ids) // 2
            enough_unused = len(set(candidate_ids) - set(previous)) >= (
                len(selected_ids) - allowed_overlap
            )
            if attempts == 1 or not enough_unused or overlap <= allowed_overlap:
                return result
        raise ModelGatewayError("模型连续返回与上一版重合超过50%的候选，未生成有效备选方案")

    def complete_requirements(
        self,
        requirement: str,
        theme: str,
        target_duration_ms: int,
        narrative: str,
    ) -> dict:
        """使用模型补全用户的视频创作约束。

        参数:
            requirement: 用户当前输入的自然语言需求。
            theme: 当前选择或输入的主题。
            target_duration_ms: 当前目标时长，单位毫秒。
            narrative: 当前选择或输入的叙事方式。

        返回:
            严格校验后的需求、主题、时长、叙事方式和约束列表。

        异常:
            ModelGatewayError: 模型调用失败或结果结构不符合协议时抛出。
        """
        result = self._request_json(
            (
                "你是视频创作需求整理助手。保持用户原意，只补充可执行约束，不得假设素材中"
                "存在未提供的内容。仅返回JSON对象，顶层必须恰好包含requirement、theme、"
                "target_duration_ms、narrative、constraints。constraints是简短字符串数组。"
            ),
            {
                "requirement": requirement,
                "theme": theme,
                "target_duration_ms": target_duration_ms,
                "narrative": narrative,
            },
            temperature=0.2,
        )
        return _validate_completed_requirements(result)

    def parse_generation_requirement(
        self,
        requirement: str,
        defaults: dict[str, Any],
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict:
        """把用户的自然语言生成需求解析为可确认的结构化创作要求。

        参数:
            requirement: 用户输入的原始视频生成需求。
            defaults: 界面快捷设置提供的主题、目标时长和叙事方式默认值。
            progress_callback: 可选的安全模型流式回复接收函数。

        返回:
            严格校验后的需求、主题、时长、叙事、受众、重点、约束、排除项和假设。

        异常:
            ModelGatewayError: 模型调用失败或结果结构不符合协议时抛出。
        """
        system_content = (
                "你是视频创作Agent的需求解析器。优先理解用户自然语言中的明确要求，"
                "没有明确提供的字段可参考defaults给出保守值，并把所有推断写入assumptions。"
                "不得假设素材中存在用户没有提供的具体人物、场景或事实。仅返回JSON对象，"
                "必须先输出面向用户、可独立阅读的requirement字段，再输出theme、"
                "target_duration_ms、narrative、audience、"
                "key_points、constraints、exclusions、assumptions。后五个复数字段必须是简短"
                "字符串数组，audience必须是简短字符串。"
        )
        user_content = {"requirement": requirement, "defaults": defaults}
        result = (
            self._request_json_stream(
                system_content,
                user_content,
                temperature=0.1,
                progress_callback=progress_callback,
                phase="requirement",
                visible_field="requirement",
            )
            if progress_callback is not None
            else self._request_json(system_content, user_content, temperature=0.1)
        )
        return _validate_parsed_generation_requirement(result)

    def parse_edit_revision(
        self,
        instruction: str,
        clips: list[dict[str, Any]],
        current: dict[str, Any],
    ) -> dict:
        """把生成后的自然语言修改解析为受控操作或整体重规划意图。

        参数:
            instruction: 用户针对当前成片提出的自然语言修改。
            clips: 仅含片段ID、序号、时长、来源名和字幕摘要的可信上下文。
            current: 当前成片需求、目标时长和叙事方式。

        返回:
            严格校验后的局部修订操作或需要确认的重规划意图。

        异常:
            ModelGatewayError: 模型调用失败或修订结果违反受控协议时抛出。
        """
        result = self._request_json(
            (
                "你是视频剪辑Agent的修改指令解析器。只能引用clips中已有clip_id。"
                "局部删除、移动和按秒缩短使用action=revise及operations；更换片段、改变主题、"
                "叙事结构、整体时长或要求换一批素材时使用action=replan。仅返回JSON对象，"
                "顶层必须恰好包含action、summary、operations、revised_requirement、"
                "target_duration_ms、narrative、requires_confirmation。operations仅允许delete、"
                "move、trim；replan必须清空operations并要求确认。不得输出路径。"
            ),
            {"instruction": instruction, "clips": clips, "current": current},
            temperature=0.1,
        )
        return _validate_edit_revision_intent(result, [item["clip_id"] for item in clips])

    def suggest_creation(
        self,
        requirement: str,
        current: dict[str, Any],
        transcript_excerpts: list[dict[str, Any]],
    ) -> dict:
        """基于可信素材字幕推荐主题、时长和叙事方式。

        参数:
            requirement: 用户当前的自然语言创作需求。
            current: 当前主题、目标时长和叙事方式。
            transcript_excerpts: 服务端提供的可信字幕摘录及其时长。

        返回:
            严格校验后的主题建议、目标时长、叙事方式建议和理由。

        异常:
            ModelGatewayError: 模型调用失败或结果结构不符合协议时抛出。
        """
        result = self._request_json(
            (
                "你是口播素材创作顾问。只能依据用户需求和给出的真实字幕摘录推荐，不得编造"
                "素材内容。仅返回JSON对象，顶层必须恰好包含themes、target_duration_ms、"
                "narratives、reason。themes和narratives分别返回1到5个简短字符串。"
            ),
            {
                "requirement": requirement,
                "current": current,
                "transcript_excerpts": transcript_excerpts,
            },
            temperature=0.2,
        )
        return _validate_creation_suggestion(result)

    def test_connection(self) -> str:
        """发送最小结构化请求以验证模型地址、凭据和模型名称。

        返回:
            连接成功后的用户可读说明。

        异常:
            ModelGatewayError: HTTP 调用失败或模型未按最小协议响应时抛出。
        """
        result = self._request_json(
            "你是连接测试助手。仅返回 JSON 对象 {\"ok\":true}。",
            {"task": "connection_test"},
        )
        if result != {"ok": True}:
            raise ModelGatewayError("模型连接成功，但响应不符合结构化输出协议")
        return "连接成功，模型支持结构化叙事规划。"

    def _request_json(
        self,
        system_content: str,
        user_content: dict,
        temperature: float = 0,
    ) -> dict:
        """执行通用结构化 Chat Completions 请求。

        参数:
            system_content: 约束模型输出协议的系统消息。
            user_content: 可安全发送给模型的结构化用户消息。
            temperature: 零到一之间的模型采样温度。

        返回:
            模型消息中解析得到的 JSON 对象。

        异常:
            ModelGatewayError: HTTP 调用失败或响应不是 JSON 对象时抛出。
        """
        if not 0 <= temperature <= 1:
            raise ValueError("temperature 必须在零到一之间")
        payload = {
            "model": self._config.model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_content},
                {
                    "role": "user",
                    "content": json.dumps(
                        user_content, ensure_ascii=False, separators=(",", ":")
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
        if not isinstance(result, dict):
            raise ModelGatewayError("模型响应必须是结构化 JSON 对象")
        return result

    def _request_json_stream(
        self,
        system_content: str,
        user_content: dict,
        temperature: float,
        progress_callback: Callable[[dict[str, Any]], None],
        phase: str = "narrative",
        visible_field: str | None = None,
    ) -> dict:
        """通过SSE增量接收结构化模型响应并报告安全进度。

        参数:
            system_content: 约束模型输出协议的系统消息。
            user_content: 可安全发送给模型的结构化用户消息。
            temperature: 零到一之间的模型采样温度。
            progress_callback: 接收阶段、标题和安全摘要的进度函数。
            phase: requirement、narrative或revision等用户可见阶段。
            visible_field: 允许从结构化正文中增量展示的用户可读字符串字段。

        返回:
            合并全部增量后解析得到的JSON对象。

        异常:
            ModelGatewayError: HTTP调用、SSE结构或最终JSON内容不合法时抛出。
        """
        if not 0 <= temperature <= 1:
            raise ValueError("temperature 必须在零到一之间")
        payload = {
            "model": self._config.model,
            "temperature": temperature,
            "stream": True,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_content},
                {
                    "role": "user",
                    "content": json.dumps(
                        user_content, ensure_ascii=False, separators=(",", ":")
                    ),
                },
            ],
        }
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"
        request = Request(
            self._endpoint(),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        parts: list[str] = []
        received_size = 0
        received_chunks = 0
        last_reported_size = 0
        last_reported_at = monotonic()
        last_visible_text = ""
        thinking_completed = False
        try:
            with urlopen(request, timeout=self._config.timeout_seconds) as response:
                progress_callback(
                    {
                        "phase": phase,
                        "event_id": f"{phase}-thinking",
                        "status": "running",
                        "title": "AI正在思考",
                        "detail": "模型连接已建立，正在生成回复",
                    }
                )
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    delta_payload = event["choices"][0].get("delta", {})
                    delta = delta_payload.get("content") or ""
                    reasoning_delta = delta_payload.get("reasoning_content") or ""
                    if not isinstance(delta, str) or not isinstance(reasoning_delta, str):
                        raise TypeError("模型流式内容必须是字符串")
                    received_chunks += 1
                    parts.append(delta)
                    received_size += len(delta)
                    now = monotonic()
                    if delta and not thinking_completed:
                        thinking_completed = True
                        progress_callback(
                            {
                                "phase": phase,
                                "event_id": f"{phase}-thinking",
                                "status": "completed",
                                "title": "AI已完成思考",
                                "detail": "正在输出可确认的结构化回复",
                            }
                        )
                    if visible_field:
                        visible_text = _extract_partial_json_string(
                            "".join(parts), visible_field
                        )
                        if visible_text and visible_text != last_visible_text:
                            last_visible_text = visible_text
                            progress_callback(
                                {
                                    "phase": phase,
                                    "event_id": f"{phase}-response",
                                    "status": "running",
                                    "title": "AI正在回复",
                                    "detail": visible_text,
                                }
                            )
                    content_advanced = received_size - last_reported_size >= 24
                    heartbeat_due = bool(reasoning_delta) and (
                        received_chunks == 1 or now - last_reported_at >= 1.0
                    )
                    if content_advanced or heartbeat_due:
                        last_reported_size = received_size
                        last_reported_at = now
                        progress_callback(
                            {
                                "phase": phase,
                                "event_id": f"{phase}-thinking",
                                "status": "running",
                                "title": "AI正在生成回复",
                                "detail": (
                                    f"模型已返回 {received_chunks} 个流式分块，"
                                    "正在生成并校验可执行方案"
                                ),
                            }
                        )
            result = json.loads("".join(parts))
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise ModelGatewayError(f"模型流式HTTP调用失败: {error}") from error
        except (UnicodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
            raise ModelGatewayError("模型流式响应不是有效的结构化JSON") from error
        if not isinstance(result, dict):
            raise ModelGatewayError("模型流式响应必须是结构化JSON对象")
        if last_visible_text:
            progress_callback(
                {
                    "phase": phase,
                    "event_id": f"{phase}-response",
                    "status": "completed",
                    "title": "AI回复已生成",
                    "detail": last_visible_text,
                }
            )
        return result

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


_NARRATIVE_ROLES = {
    "hook",
    "background",
    "point",
    "explanation",
    "example",
    "conclusion",
    "call_to_action",
}


def _extract_partial_json_string(content: str, field: str) -> str:
    """从尚未完成的JSON正文中提取指定字符串字段的可见部分。

    参数:
        content: 已累计收到、可能尚不完整的JSON正文。
        field: 允许向用户展示的字符串字段名。

    返回:
        已完成反转义的字段可见文本；字段尚未开始时返回空字符串。
    """
    marker = f'"{field}"'
    marker_index = content.find(marker)
    if marker_index < 0:
        return ""
    colon_index = content.find(":", marker_index + len(marker))
    if colon_index < 0:
        return ""
    quote_index = colon_index + 1
    while quote_index < len(content) and content[quote_index].isspace():
        quote_index += 1
    if quote_index >= len(content) or content[quote_index] != '"':
        return ""
    visible: list[str] = []
    index = quote_index + 1
    escapes = {
        '"': '"',
        "\\": "\\",
        "/": "/",
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
    }
    while index < len(content):
        character = content[index]
        if character == '"':
            break
        if character != "\\":
            visible.append(character)
            index += 1
            continue
        if index + 1 >= len(content):
            break
        escaped = content[index + 1]
        if escaped == "u":
            code = content[index + 2 : index + 6]
            if len(code) < 4:
                break
            try:
                visible.append(chr(int(code, 16)))
            except ValueError:
                break
            index += 6
            continue
        visible.append(escapes.get(escaped, escaped))
        index += 2
    return "".join(visible).strip()


def _validate_narrative_plan(result: Any, candidate_ids: list[str]) -> dict:
    """严格校验模型返回的叙事候选选择结果。

    参数:
        result: 已解析的模型 JSON 内容。
        candidate_ids: 服务端提供的完整候选 ID 列表。

    返回:
        仅包含可信候选引用的叙事规划字典。

    异常:
        ModelGatewayError: 顶层结构、槽位、候选 ID 或建议不符合协议时抛出。
    """
    required_keys = {"slots", "missing_roles", "reshoot_suggestions"}
    allowed_key_sets = (required_keys, required_keys | {"summary"})
    if not isinstance(result, dict) or set(result) not in allowed_key_sets:
        raise ModelGatewayError("叙事模型结果顶层字段不符合协议")
    if "summary" in result:
        _validate_short_text(result["summary"], "summary", maximum=500)
    slots = result["slots"]
    if not isinstance(slots, list):
        raise ModelGatewayError("叙事模型 slots 必须是数组")
    seen: set[str] = set()
    for item in slots:
        if not isinstance(item, dict) or set(item) != {"role", "passage_id", "reason"}:
            raise ModelGatewayError("每个叙事槽位必须仅包含 role、passage_id 和 reason")
        role, passage_id, reason = item["role"], item["passage_id"], item["reason"]
        if role not in _NARRATIVE_ROLES:
            raise ModelGatewayError(f"模型返回非法叙事槽位: {role}")
        if passage_id not in candidate_ids:
            raise ModelGatewayError(f"模型返回未知候选 ID: {passage_id}")
        if passage_id in seen:
            raise ModelGatewayError(f"模型重复选择候选 ID: {passage_id}")
        if not isinstance(reason, str) or not reason.strip():
            raise ModelGatewayError("叙事槽位 reason 必须是非空字符串")
        seen.add(passage_id)
    missing_roles = result["missing_roles"]
    if not isinstance(missing_roles, list) or any(
        role not in _NARRATIVE_ROLES for role in missing_roles
    ):
        raise ModelGatewayError("模型返回非法叙事槽位")
    suggestions = result["reshoot_suggestions"]
    if not isinstance(suggestions, list) or any(
        not isinstance(item, str) or not item.strip() for item in suggestions
    ):
        raise ModelGatewayError("补拍建议必须是非空字符串数组")
    return result


def _validate_completed_requirements(result: Any) -> dict:
    """校验模型补全后的结构化创作需求。

    参数:
        result: 已解析的模型JSON对象。

    返回:
        通过字段、文本和时长校验的创作需求。

    异常:
        ModelGatewayError: 字段集合、文本、时长或约束不合法时抛出。
    """
    expected = {"requirement", "theme", "target_duration_ms", "narrative", "constraints"}
    if not isinstance(result, dict) or set(result) != expected:
        raise ModelGatewayError("需求补全结果顶层字段不符合协议")
    for field in ("requirement", "theme", "narrative"):
        _validate_short_text(result[field], field, maximum=1000 if field == "requirement" else 80)
    _validate_target_duration(result["target_duration_ms"])
    constraints = result["constraints"]
    if not isinstance(constraints, list) or len(constraints) > 12:
        raise ModelGatewayError("constraints必须是最多12项的数组")
    for item in constraints:
        _validate_short_text(item, "constraint", maximum=160)
    return result


def _validate_parsed_generation_requirement(result: Any) -> dict:
    """校验模型解析出的结构化视频生成需求。

    参数:
        result: 已解析的模型JSON对象。

    返回:
        字段集合、文本、时长和列表内容均可信的结构化需求。

    异常:
        ModelGatewayError: 字段、文本、时长或列表内容不符合协议时抛出。
    """
    expected = {
        "requirement",
        "theme",
        "target_duration_ms",
        "narrative",
        "audience",
        "key_points",
        "constraints",
        "exclusions",
        "assumptions",
    }
    if not isinstance(result, dict) or set(result) != expected:
        raise ModelGatewayError("需求解析结果顶层字段不符合协议")
    for field in ("requirement", "theme", "narrative", "audience"):
        maximum = 1000 if field == "requirement" else 120
        _validate_short_text(result[field], field, maximum=maximum)
    _validate_target_duration(result["target_duration_ms"])
    for field in ("key_points", "constraints", "exclusions", "assumptions"):
        values = result[field]
        if not isinstance(values, list) or len(values) > 12:
            raise ModelGatewayError(f"{field}必须是最多12项的数组")
        for item in values:
            _validate_short_text(item, field, maximum=160)
    return result


def _validate_edit_revision_intent(result: Any, clip_ids: list[str]) -> dict:
    """校验模型解析出的局部修订或整体重规划意图。

    参数:
        result: 已解析的模型JSON对象。
        clip_ids: 服务端提供给模型的可信片段ID。

    返回:
        仅引用可信片段且符合确认规则的修订意图。

    异常:
        ModelGatewayError: 字段、操作、片段引用或确认规则不合法时抛出。
    """
    expected = {
        "action",
        "summary",
        "operations",
        "revised_requirement",
        "target_duration_ms",
        "narrative",
        "requires_confirmation",
    }
    if not isinstance(result, dict) or set(result) != expected:
        raise ModelGatewayError("剪辑修改解析结果顶层字段不符合协议")
    if result["action"] not in {"revise", "replan"}:
        raise ModelGatewayError("action必须是revise或replan")
    _validate_short_text(result["summary"], "summary", maximum=300)
    operations = result["operations"]
    if not isinstance(operations, list) or len(operations) > 20:
        raise ModelGatewayError("operations必须是最多20项的数组")
    known_ids = set(clip_ids)
    for operation in operations:
        if not isinstance(operation, dict):
            raise ModelGatewayError("剪辑修改操作必须是JSON对象")
        kind = operation.get("operation")
        allowed_keys = {
            "delete": {"operation", "clip_id"},
            "move": {"operation", "clip_id", "before_clip_id"},
            "trim": {"operation", "clip_id", "source_start_ms", "duration_ms"},
        }
        if kind not in allowed_keys or set(operation) != allowed_keys[kind]:
            raise ModelGatewayError("剪辑修改操作字段不符合受控协议")
        if operation.get("clip_id") not in known_ids:
            raise ModelGatewayError("剪辑修改引用了未知片段ID")
        if kind == "move":
            before_id = operation.get("before_clip_id")
            if before_id is not None and before_id not in known_ids:
                raise ModelGatewayError("移动操作引用了未知目标片段ID")
        if kind == "trim":
            for field in ("source_start_ms", "duration_ms"):
                value = operation.get(field)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ModelGatewayError(f"{field}必须是非负整数")
            if operation["duration_ms"] == 0:
                raise ModelGatewayError("duration_ms必须大于零")
    requires_confirmation = result["requires_confirmation"]
    if not isinstance(requires_confirmation, bool):
        raise ModelGatewayError("requires_confirmation必须是布尔值")
    if result["action"] == "revise":
        if not operations or requires_confirmation:
            raise ModelGatewayError("局部修订必须包含操作且无需整体确认")
        if any(result[field] is not None for field in ("revised_requirement", "target_duration_ms", "narrative")):
            raise ModelGatewayError("局部修订不能携带重规划字段")
    else:
        if operations or not requires_confirmation:
            raise ModelGatewayError("整体重规划必须清空操作并等待确认")
        _validate_short_text(result["revised_requirement"], "revised_requirement", 1000)
        if result["target_duration_ms"] is not None:
            _validate_target_duration(result["target_duration_ms"])
        if result["narrative"] is not None:
            _validate_short_text(result["narrative"], "narrative", 120)
    return result


def _validate_creation_suggestion(result: Any) -> dict:
    """校验模型基于素材返回的创作建议。

    参数:
        result: 已解析的模型JSON对象。

    返回:
        通过字段、文本和时长校验的创作建议。

    异常:
        ModelGatewayError: 字段集合、建议数组、时长或理由不合法时抛出。
    """
    if not isinstance(result, dict) or set(result) != {
        "themes", "target_duration_ms", "narratives", "reason"
    }:
        raise ModelGatewayError("素材创作建议顶层字段不符合协议")
    for field in ("themes", "narratives"):
        values = result[field]
        if not isinstance(values, list) or not 1 <= len(values) <= 5:
            raise ModelGatewayError(f"{field}必须包含1到5项建议")
        for item in values:
            _validate_short_text(item, field, maximum=80)
    _validate_target_duration(result["target_duration_ms"])
    _validate_short_text(result["reason"], "reason", maximum=500)
    return result


def _validate_short_text(value: Any, field: str, maximum: int) -> None:
    """校验模型返回的非空短文本。

    参数:
        value: 待校验的模型字段值。
        field: 用于错误说明的字段名。
        maximum: 允许的最大字符数。

    异常:
        ModelGatewayError: 文本为空、类型错误或超过长度限制时抛出。
    """
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ModelGatewayError(f"{field}必须是长度不超过{maximum}的非空字符串")


def _validate_target_duration(value: Any) -> None:
    """校验模型返回的目标成片时长。

    参数:
        value: 待校验的毫秒时长。

    异常:
        ModelGatewayError: 时长不是5秒到10分钟内的整数时抛出。
    """
    if isinstance(value, bool) or not isinstance(value, int) or not 5000 <= value <= 600000:
        raise ModelGatewayError("target_duration_ms必须是5000到600000之间的整数")
