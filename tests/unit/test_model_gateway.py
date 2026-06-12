from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from video_agent.models import ModelGatewayConfig, ModelGatewayError, OpenAICompatibleModelGateway


class _ModelHandler(BaseHTTPRequestHandler):
    """提供模型网关单元测试使用的本地 HTTP 响应器。"""

    response_content = '{"rankings":[]}'
    received: dict | None = None
    authorization: str | None = None

    def do_POST(self) -> None:
        """接收请求并返回 OpenAI-compatible Chat Completions 响应。"""
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).received = json.loads(body)
        type(self).authorization = self.headers.get("Authorization")
        response = {
            "choices": [{"message": {"content": type(self).response_content}}],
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
            '{"rankings":[{"id":"candidate-0001","score":1,"reason":"x"},'
            '{"id":"candidate-0001","score":2,"reason":"y"}]}',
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
