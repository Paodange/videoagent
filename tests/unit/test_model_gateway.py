from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from video_agent.models import (
    ModelGatewayConfig,
    ModelGatewayError,
    OpenAICompatibleModelGateway,
)


class _ModelHandler(BaseHTTPRequestHandler):
    """提供模型网关单元测试使用的本地 HTTP 响应器。"""

    response_content = '{"rankings":[]}'
    response_contents: list[str] = []
    received: dict | None = None
    received_requests: list[dict] = []
    authorization: str | None = None
    emit_reasoning_chunks = False

    def do_POST(self) -> None:
        """接收请求并返回 OpenAI-compatible Chat Completions 响应。"""
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).received = json.loads(body)
        type(self).received_requests.append(type(self).received)
        type(self).authorization = self.headers.get("Authorization")
        content = (
            type(self).response_contents.pop(0)
            if type(self).response_contents
            else type(self).response_content
        )
        if type(self).received.get("stream") is True:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if type(self).emit_reasoning_chunks:
                for reasoning in ("正在分析候选", "正在组织结构"):
                    event = {
                        "choices": [
                            {
                                "delta": {
                                    "content": None,
                                    "reasoning_content": reasoning,
                                }
                            }
                        ]
                    }
                    self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                    self.wfile.flush()
            for offset in range(0, len(content), 18):
                event = {
                    "choices": [
                        {"delta": {"content": content[offset : offset + 18]}}
                    ]
                }
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        response = {
            "choices": [{"message": {"content": content}}],
        }
        encoded = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args) -> None:
        """忽略测试 HTTP 服务的访问日志。

        参数:
            format: 日志格式字符串。
            args: 日志格式参数。
        """


@pytest.fixture
def model_server():
    """启动并关闭本地假模型 HTTP 服务。

    返回:
        本地服务基础 URL。
    """
    _ModelHandler.response_contents = []
    _ModelHandler.received_requests = []
    _ModelHandler.emit_reasoning_chunks = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ModelHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        server.shutdown()
        thread.join()


def test_gateway_sends_openai_compatible_request_and_returns_strict_ranking(model_server) -> None:
    """验证网关发送兼容请求并解析严格排序结果。

    参数:
        model_server: 本地假模型服务基础 URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "rankings": [
                {"id": "candidate-0002", "score": 95, "reason": "更符合日落氛围"},
                {"id": "candidate-0001", "score": 10, "reason": "相关性较弱"},
            ]
        }
    )
    gateway = OpenAICompatibleModelGateway(
        ModelGatewayConfig(model_server, "fake-model", "secret")
    )
    candidates = [
        {"id": "candidate-0001", "path": "a.mp4", "technical_metadata": {}},
        {"id": "candidate-0002", "path": "b.mp4", "technical_metadata": {}},
    ]

    ranked = gateway.rank_materials("日落", candidates)

    assert [item["id"] for item in ranked] == ["candidate-0002", "candidate-0001"]
    assert _ModelHandler.received["model"] == "fake-model"
    assert _ModelHandler.authorization == "Bearer secret"
    user_content = json.loads(_ModelHandler.received["messages"][1]["content"])
    assert user_content == {"requirement": "日落", "candidates": candidates}


@pytest.mark.parametrize(
    "content, message",
    [
        ("not json", "结构化 JSON"),
        ('{"rankings":[{"id":"unknown","score":1,"reason":"x"}]}', "未知候选 ID"),
        (
            (
                '{"rankings":[{"id":"candidate-0001","score":1,"reason":"x"},'
                '{"id":"candidate-0001","score":2,"reason":"y"}]}'
            ),
            "重复返回候选 ID",
        ),
        ('{"rankings":[]}', "遗漏候选 ID"),
        ('{"rankings":[{"id":"candidate-0001","score":101,"reason":"x"}]}', "非法 score"),
        (
            '{"rankings":[{"id":"candidate-0001","score":1,"reason":"x","path":"evil.mp4"}]}',
            "仅包含 id、score 和 reason",
        ),
    ],
)
def test_gateway_rejects_invalid_model_results(model_server, content: str, message: str) -> None:
    """验证网关拒绝非 JSON、非法 ID、非法分数和额外字段。

    参数:
        model_server: 本地假模型服务基础 URL。
        content: 假模型返回的消息内容。
        message: 期望出现的错误文本。
    """
    _ModelHandler.response_content = content
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match=message):
        gateway.rank_materials(
            "需求",
            [{"id": "candidate-0001", "path": "trusted.mp4", "technical_metadata": {}}],
        )


def test_gateway_rejects_score_order_inconsistent_with_ranking(model_server) -> None:
    """验证网关拒绝分数与排序顺序自相矛盾的结果。

    参数:
        model_server: 本地假模型服务基础 URL。
    """
    _ModelHandler.response_content = (
        '{"rankings":[{"id":"candidate-0001","score":10,"reason":"x"},'
        '{"id":"candidate-0002","score":20,"reason":"y"}]}'
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match="从高到低"):
        gateway.rank_materials(
            "需求",
            [
                {"id": "candidate-0001", "path": "a.mp4", "technical_metadata": {}},
                {"id": "candidate-0002", "path": "b.mp4", "technical_metadata": {}},
            ],
        )


def test_model_gateway_config_reads_environment(monkeypatch) -> None:
    """验证模型网关配置完全由通用环境变量提供。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_MODEL_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("VIDEO_AGENT_MODEL_API_KEY", "key")
    monkeypatch.setenv("VIDEO_AGENT_MODEL", "model")

    config = ModelGatewayConfig.from_env()

    assert config == ModelGatewayConfig("http://localhost:1234/v1", "model", "key")


def test_gateway_tests_structured_connection(model_server) -> None:
    """验证模型连接测试要求服务支持结构化JSON响应。

    参数:
        model_server: 本地假模型服务基础 URL。
    """
    _ModelHandler.response_content = '{"ok":true}'
    gateway = OpenAICompatibleModelGateway(
        ModelGatewayConfig(model_server, "fake-model", "secret")
    )

    message = gateway.test_connection()

    assert message == "连接成功，模型支持结构化叙事规划。"
    assert _ModelHandler.received["response_format"] == {"type": "json_object"}


def test_gateway_plans_narrative_with_existing_passage_ids(model_server) -> None:
    """验证叙事规划只能为既有候选分配合法槽位。

    参数:
        model_server: 本地假模型服务基础 URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "slots": [
                {"role": "hook", "passage_id": "passage-1", "reason": "提出问题"},
                {"role": "conclusion", "passage_id": "passage-2", "reason": "总结观点"},
            ],
            "missing_roles": ["point"],
            "reshoot_suggestions": ["补拍明确的核心观点"],
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))
    candidates = [
        {"id": "passage-1", "text": "为什么混剪会乱？", "duration_ms": 1000},
        {"id": "passage-2", "text": "所以要先规划逻辑。", "duration_ms": 1200},
    ]

    result = gateway.plan_narrative("解释混剪逻辑", 3000, candidates)

    assert [item["passage_id"] for item in result["slots"]] == ["passage-1", "passage-2"]
    user_content = json.loads(_ModelHandler.received["messages"][1]["content"])
    assert user_content == {
        "requirement": "解释混剪逻辑",
        "target_duration_ms": 3000,
        "candidates": candidates,
        "previous_passage_ids": [],
        "variation_index": 0,
    }
    assert _ModelHandler.received["temperature"] == 0.25


def test_gateway_streams_safe_narrative_progress(model_server) -> None:
    """验证叙事规划通过SSE接收内容并报告安全增量进度。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "summary": "先提出问题，再用可信素材给出结论。",
            "slots": [
                {"role": "hook", "passage_id": "passage-1", "reason": "提出问题"}
            ],
            "missing_roles": [],
            "reshoot_suggestions": [],
        }
    )
    events = []
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.plan_narrative(
        "生成叙事",
        3000,
        [{"id": "passage-1", "text": "为什么需要规划？", "duration_ms": 1000}],
        progress_callback=events.append,
    )

    assert result["slots"][0]["passage_id"] == "passage-1"
    assert _ModelHandler.received["stream"] is True
    assert events
    assert events[-1]["phase"] == "narrative"
    assert events[-1]["status"] == "completed"
    assert events[-1]["detail"] == "先提出问题，再用可信素材给出结论。"
    assert any(event["title"] == "AI正在回复" for event in events)


def test_gateway_reports_safe_progress_for_deepseek_reasoning_chunks(model_server) -> None:
    """验证DeepSeek思考模式正文到达前也会产生安全流式心跳。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.emit_reasoning_chunks = True
    _ModelHandler.response_content = json.dumps(
        {
            "slots": [
                {"role": "hook", "passage_id": "passage-1", "reason": "提出问题"}
            ],
            "missing_roles": [],
            "reshoot_suggestions": [],
        }
    )
    events = []
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.plan_narrative(
        "生成叙事",
        3000,
        [{"id": "passage-1", "text": "为什么需要规划？", "duration_ms": 1000}],
        progress_callback=events.append,
    )

    assert result["slots"][0]["passage_id"] == "passage-1"
    assert events
    assert any(
        event["detail"].startswith("模型已返回 1 个流式分块")
        for event in events
    )
    assert all("正在分析候选" not in event["detail"] for event in events)


def test_gateway_requests_alternative_narrative_with_previous_candidates(
    model_server,
) -> None:
    """验证备选叙事把上一版候选ID和方案序号传给模型。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "slots": [
                {"role": "point", "passage_id": "passage-2", "reason": "采用不同观点"}
            ],
            "missing_roles": [],
            "reshoot_suggestions": [],
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))
    candidates = [
        {"id": "passage-1", "text": "第一版观点。", "duration_ms": 1000},
        {"id": "passage-2", "text": "另一种观点。", "duration_ms": 1000},
    ]

    gateway.plan_narrative(
        "生成备选方案",
        3000,
        candidates,
        previous_passage_ids=["passage-1"],
        variation_index=1,
    )

    user_content = json.loads(_ModelHandler.received["messages"][1]["content"])
    assert user_content["previous_passage_ids"] == ["passage-1"]
    assert user_content["variation_index"] == 1


def test_gateway_retries_when_alternative_repeats_previous_selection(
    model_server,
) -> None:
    """验证模型原样返回上一版时会再次要求更换可用候选。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    repeated = json.dumps(
        {
            "slots": [{"role": "point", "passage_id": "passage-1", "reason": "重复"}],
            "missing_roles": [],
            "reshoot_suggestions": [],
        }
    )
    changed = json.dumps(
        {
            "slots": [{"role": "point", "passage_id": "passage-2", "reason": "替换"}],
            "missing_roles": [],
            "reshoot_suggestions": [],
        }
    )
    _ModelHandler.response_contents = [repeated, changed]
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.plan_narrative(
        "生成备选方案",
        3000,
        [
            {"id": "passage-1", "text": "上一版。", "duration_ms": 1000},
            {"id": "passage-2", "text": "备选。", "duration_ms": 1000},
        ],
        previous_passage_ids=["passage-1"],
        variation_index=1,
    )

    assert result["slots"][0]["passage_id"] == "passage-2"
    assert len(_ModelHandler.received_requests) == 2
    retry = json.loads(_ModelHandler.received_requests[1]["messages"][1]["content"])
    assert "必须更换" in retry["retry_reason"]
    assert _ModelHandler.received_requests[1]["temperature"] == 0.45


def test_gateway_rejects_alternative_with_more_than_half_overlap(model_server) -> None:
    """验证重新生成不能仅调整上一版片段顺序或替换少量候选。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    repeated = json.dumps(
        {
            "slots": [
                {"role": "hook", "passage_id": "old-2", "reason": "调整顺序"},
                {"role": "point", "passage_id": "old-1", "reason": "仍用旧观点"},
            ],
            "missing_roles": [],
            "reshoot_suggestions": [],
        }
    )
    _ModelHandler.response_contents = [repeated, repeated, repeated]
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match="重合超过50%"):
        gateway.plan_narrative(
            "生成明显不同的备选",
            3000,
            [
                {"id": "old-1", "text": "旧一。", "duration_ms": 1000},
                {"id": "old-2", "text": "旧二。", "duration_ms": 1000},
                {"id": "new-1", "text": "新一。", "duration_ms": 1000},
                {"id": "new-2", "text": "新二。", "duration_ms": 1000},
            ],
            previous_passage_ids=["old-1", "old-2"],
            variation_index=1,
        )

    assert len(_ModelHandler.received_requests) == 3


@pytest.mark.parametrize(
    "content, message",
    [
        (
            (
                '{"slots":[{"role":"hook","passage_id":"unknown","reason":"x"}],'
                '"missing_roles":[],"reshoot_suggestions":[]}'
            ),
            "未知候选 ID",
        ),
        (
            (
                '{"slots":[{"role":"hook","passage_id":"passage-1","reason":"x"},'
                '{"role":"point","passage_id":"passage-1","reason":"y"}],'
                '"missing_roles":[],"reshoot_suggestions":[]}'
            ),
            "重复选择候选 ID",
        ),
        (
            (
                '{"slots":[{"role":"invented","passage_id":"passage-1","reason":"x"}],'
                '"missing_roles":[],"reshoot_suggestions":[]}'
            ),
            "非法叙事槽位",
        ),
        (
            (
                '{"slots":[{"role":"hook","passage_id":"passage-1","reason":"x",'
                '"text":"模型改写的台词"}],"missing_roles":[],'
                '"reshoot_suggestions":[]}'
            ),
            "仅包含 role、passage_id 和 reason",
        ),
    ],
)
def test_gateway_rejects_invalid_narrative_plan(
    model_server, content: str, message: str
) -> None:
    """验证叙事网关拒绝未知、重复、非法槽位和模型新增台词。

    参数:
        model_server: 本地假模型服务基础 URL。
        content: 假模型返回的结构化消息。
        message: 期望出现的错误文本。
    """
    _ModelHandler.response_content = content
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match=message):
        gateway.plan_narrative(
            "需求",
            3000,
            [{"id": "passage-1", "text": "可信原文。", "duration_ms": 1000}],
        )


def test_gateway_completes_structured_requirements(model_server) -> None:
    """验证模型补全返回可确认的严格结构化创作需求。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "requirement": "制作真诚的招聘口播，结尾邀请加入",
            "theme": "靠谱团队",
            "target_duration_ms": 30000,
            "narrative": "问题—解决",
            "constraints": ["保留完整句", "删除重复观点", "保留原声"],
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.complete_requirements("制作招聘视频", "招聘", 20000, "故事叙述")

    assert result["theme"] == "靠谱团队"
    assert result["constraints"] == ["保留完整句", "删除重复观点", "保留原声"]
    user_content = json.loads(_ModelHandler.received["messages"][1]["content"])
    assert user_content["target_duration_ms"] == 20000
    assert _ModelHandler.received["temperature"] == 0.2


def test_gateway_parses_generation_requirement(model_server) -> None:
    """验证模型把自然语言生成需求解析为可确认的完整结构。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "requirement": "制作30秒招聘视频，先讲痛点再讲岗位价值",
            "theme": "招聘",
            "target_duration_ms": 30000,
            "narrative": "痛点—价值",
            "audience": "求职者",
            "key_points": ["招聘痛点", "岗位价值"],
            "constraints": ["保留完整句"],
            "exclusions": ["不要无关内容"],
            "assumptions": ["按通用口播处理"],
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.parse_generation_requirement(
        "剪一个招聘视频",
        {"theme": "招聘", "target_duration_ms": 20000, "narrative": "故事叙述"},
    )

    assert result["target_duration_ms"] == 30000
    assert result["key_points"] == ["招聘痛点", "岗位价值"]
    user_content = json.loads(_ModelHandler.received["messages"][1]["content"])
    assert user_content["requirement"] == "剪一个招聘视频"
    assert _ModelHandler.received["temperature"] == 0.1


def test_gateway_streams_visible_generation_requirement(model_server) -> None:
    """验证需求解析把用户可读requirement字段增量发送到桌面端。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "requirement": "制作30秒招聘视频，先讲痛点再讲岗位价值",
            "theme": "招聘",
            "target_duration_ms": 30000,
            "narrative": "痛点—价值",
            "audience": "求职者",
            "key_points": ["招聘痛点", "岗位价值"],
            "constraints": ["保留完整句"],
            "exclusions": [],
            "assumptions": [],
        }
    )
    events = []
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.parse_generation_requirement(
        "剪一个招聘视频",
        {"theme": "招聘", "target_duration_ms": 20000, "narrative": "故事叙述"},
        progress_callback=events.append,
    )

    assert result["target_duration_ms"] == 30000
    response_events = [event for event in events if event["event_id"] == "requirement-response"]
    assert len(response_events) > 1
    assert response_events[-1]["status"] == "completed"
    assert response_events[-1]["detail"] == result["requirement"]


def test_gateway_parses_local_edit_revision(model_server) -> None:
    """验证模型把自然语言修改解析为仅引用可信片段的受控操作。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "action": "revise",
            "summary": "删除第二段",
            "operations": [{"operation": "delete", "clip_id": "clip-2"}],
            "revised_requirement": None,
            "target_duration_ms": None,
            "narrative": None,
            "requires_confirmation": False,
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))
    clips = [
        {"clip_id": "clip-1", "index": 1, "duration_ms": 3000, "source": "a.mp4", "text": "开场"},
        {"clip_id": "clip-2", "index": 2, "duration_ms": 4000, "source": "b.mp4", "text": "背景"},
    ]

    result = gateway.parse_edit_revision(
        "删掉第二段", clips, {"requirement": "招聘视频", "target_duration_ms": 20000}
    )

    assert result["operations"] == [{"operation": "delete", "clip_id": "clip-2"}]
    assert _ModelHandler.received["temperature"] == 0.1


def test_gateway_parses_edit_replan_with_confirmation(model_server) -> None:
    """验证更换选段和结构的指令被解析为需要确认的整体重规划。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "action": "replan",
            "summary": "改成问题—解决结构并更换开场",
            "operations": [],
            "revised_requirement": "保留招聘主题，换一个更有冲击力的开场",
            "target_duration_ms": 25000,
            "narrative": "问题—解决",
            "requires_confirmation": True,
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    result = gateway.parse_edit_revision(
        "压到25秒并换一个开头",
        [{"clip_id": "clip-1", "index": 1, "duration_ms": 3000, "source": "a.mp4", "text": "开场"}],
        {"requirement": "招聘视频", "target_duration_ms": 30000},
    )

    assert result["action"] == "replan"
    assert result["requires_confirmation"] is True


def test_gateway_rejects_edit_revision_with_unknown_clip(model_server) -> None:
    """验证自然语言修订不能引用模型自行编造的片段ID。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "action": "revise",
            "summary": "删除未知片段",
            "operations": [{"operation": "delete", "clip_id": "invented"}],
            "revised_requirement": None,
            "target_duration_ms": None,
            "narrative": None,
            "requires_confirmation": False,
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match="未知片段"):
        gateway.parse_edit_revision(
            "删除第二段",
            [{"clip_id": "clip-1", "index": 1}],
            {"requirement": "招聘视频"},
        )


@pytest.mark.parametrize(
    "content,message",
    [
        ('{"requirement":"x"}', "顶层字段"),
        (
            '{"requirement":"x","theme":"t","target_duration_ms":30000,'
            '"narrative":"n","audience":"a","key_points":[1],'
            '"constraints":[],"exclusions":[],"assumptions":[]}',
            "key_points",
        ),
    ],
)
def test_gateway_rejects_invalid_parsed_generation_requirement(
    model_server, content: str, message: str
) -> None:
    """验证需求解析拒绝缺失字段和非法列表内容。

    参数:
        model_server: 本地假模型服务基础URL。
        content: 假模型返回内容。
        message: 期望错误文本。
    """
    _ModelHandler.response_content = content
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match=message):
        gateway.parse_generation_requirement(
            "需求",
            {"theme": "主题", "target_duration_ms": 20000, "narrative": "叙事"},
        )


@pytest.mark.parametrize(
    "content,message",
    [
        ('{"requirement":"x"}', "顶层字段"),
        (
            '{"requirement":"x","theme":"t","target_duration_ms":1000,'
            '"narrative":"n","constraints":[]}',
            "target_duration_ms",
        ),
        (
            '{"requirement":"x","theme":"t","target_duration_ms":20000,'
            '"narrative":"n","constraints":[1]}',
            "constraint",
        ),
    ],
)
def test_gateway_rejects_invalid_completed_requirements(
    model_server, content: str, message: str
) -> None:
    """验证需求补全拒绝字段缺失、非法时长和非文本约束。

    参数:
        model_server: 本地假模型服务基础URL。
        content: 假模型返回内容。
        message: 期望错误文本。
    """
    _ModelHandler.response_content = content
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))

    with pytest.raises(ModelGatewayError, match=message):
        gateway.complete_requirements("需求", "主题", 20000, "叙事")


def test_gateway_suggests_creation_from_trusted_transcripts(model_server) -> None:
    """验证模型基于服务端字幕摘录返回严格创作建议。

    参数:
        model_server: 本地假模型服务基础URL。
    """
    _ModelHandler.response_content = json.dumps(
        {
            "themes": ["团队成长", "真实员工故事"],
            "target_duration_ms": 45000,
            "narratives": ["故事弧线", "案例证明"],
            "reason": "素材包含经历、转折和结论，适合递进表达。",
        }
    )
    gateway = OpenAICompatibleModelGateway(ModelGatewayConfig(model_server, "fake-model"))
    excerpts = [{"id": "p1", "text": "我从新人开始成长。", "duration_ms": 3000}]

    result = gateway.suggest_creation(
        "突出团队成长",
        {"theme": "招聘", "target_duration_ms": 30000, "narrative": "故事叙述"},
        excerpts,
    )

    assert result["target_duration_ms"] == 45000
    assert result["narratives"] == ["故事弧线", "案例证明"]
    user_content = json.loads(_ModelHandler.received["messages"][1]["content"])
    assert user_content["transcript_excerpts"] == excerpts
