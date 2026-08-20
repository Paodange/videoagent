from __future__ import annotations

import base64
import json
from email.utils import formatdate
from pathlib import Path
from urllib.request import Request

import pytest

from video_agent.demos.aliyun_fun_asr import (
    FunAsrDemoClient,
    FunAsrDemoConfig,
    FunAsrDemoError,
    find_transcription_url,
)
from video_agent.demos.aliyun_liveportrait import (
    LivePortraitDemoClient,
    LivePortraitDemoConfig,
    LivePortraitDemoError,
)
from video_agent.demos.xfyun_hakka import (
    XfyunDialectDemoClient,
    XfyunDialectDemoConfig,
    XfyunDialectDemoError,
    _extract_text,
    build_xfyun_auth_url,
)


class _FakeResponse:
    """模拟 urllib 上下文响应。"""

    def __init__(self, payload: dict) -> None:
        """初始化假响应。

        参数:
            payload: 待编码为 JSON 的响应对象。
        """
        self._payload = payload

    def __enter__(self) -> _FakeResponse:
        """进入响应上下文。

        返回:
            当前假响应。
        """
        return self

    def __exit__(self, *args) -> None:
        """退出响应上下文。

        参数:
            args: 上下文管理器传入的异常信息。
        """

    def read(self) -> bytes:
        """读取响应内容。

        返回:
            JSON 编码后的响应字节。
        """
        return json.dumps(self._payload).encode("utf-8")


def test_xfyun_auth_url_contains_required_signed_parameters() -> None:
    """验证讯飞鉴权 URL 包含固定签名参数。"""
    date = formatdate(0, localtime=False, usegmt=True)
    url = build_xfyun_auth_url("wss://iat.cn-huabei-1.xf-yun.com/v1", "key", "secret", date)

    assert url.startswith("wss://iat.cn-huabei-1.xf-yun.com/v1?")
    assert "authorization=" in url
    assert "host=iat.cn-huabei-1.xf-yun.com" in url


def test_xfyun_extract_text_decodes_nested_words() -> None:
    """验证讯飞响应中的 base64 结果可以提取为文本。"""
    text_payload = {
        "ws": [
            {"cw": [{"w": "涯"}]},
            {"cw": [{"w": "讲"}]},
            {"cw": [{"w": "客家话"}]},
        ]
    }
    event = {
        "payload": {
            "result": {
                "text": base64.b64encode(
                    json.dumps(text_payload, ensure_ascii=False).encode("utf-8")
                ).decode("utf-8")
            }
        }
    }

    assert _extract_text(event) == "涯讲客家话"


def test_xfyun_demo_client_sends_frames_and_collects_text(tmp_path: Path) -> None:
    """验证讯飞 DEMO 客户端发送音频帧并汇总识别文本。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    pcm = tmp_path / "audio.pcm"
    pcm.write_bytes(b"0" * 1400)
    text_payload = {"ws": [{"cw": [{"w": "客家话"}]}]}
    event = {
        "header": {"code": 0, "status": 2},
        "payload": {
            "result": {
                "text": base64.b64encode(json.dumps(text_payload).encode()).decode()
            }
        },
    }

    class _FakeWebSocket:
        """模拟讯飞 WebSocket 连接。"""

        def __init__(self) -> None:
            """初始化假连接。"""
            self.sent: list[str] = []

        def send(self, message: str) -> None:
            """记录发送帧。

            参数:
                message: 发送到 WebSocket 的 JSON 文本。
            """
            self.sent.append(message)

        def recv(self) -> str:
            """返回最终识别结果。

            返回:
                JSON 编码的讯飞响应。
            """
            return json.dumps(event)

        def close(self) -> None:
            """关闭假连接。"""

    socket = _FakeWebSocket()
    client = XfyunDialectDemoClient(
        XfyunDialectDemoConfig("appid", "key", "secret"),
        websocket_factory=lambda _url, _timeout: socket,
        sleep=lambda _seconds: None,
    )

    result = client.transcribe_pcm(pcm)

    assert result["text"] == "客家话"
    assert len(socket.sent) == 2
    assert json.loads(socket.sent[-1])["payload"]["audio"]["status"] == 2


def test_xfyun_demo_rejects_empty_pcm(tmp_path: Path) -> None:
    """验证空 PCM 文件会被拒绝。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    pcm = tmp_path / "empty.pcm"
    pcm.write_bytes(b"")
    client = XfyunDialectDemoClient(XfyunDialectDemoConfig("appid", "key", "secret"))

    with pytest.raises(XfyunDialectDemoError, match="为空"):
        client.transcribe_pcm(pcm)


def test_fun_asr_submit_query_and_download() -> None:
    """验证 Fun-ASR 提交、查询和下载结果使用正确的接口参数。"""
    requests: list[Request] = []

    def opener(request: Request, timeout: float):
        """模拟 Fun-ASR HTTP 调用。

        参数:
            request: 待发送请求。
            timeout: 请求超时时间。

        返回:
            与请求阶段对应的假 JSON 响应。
        """
        requests.append(request)
        assert timeout == 12
        if request.full_url.endswith("/transcription"):
            return _FakeResponse({"output": {"task_id": "asr-task", "task_status": "PENDING"}})
        if request.full_url.endswith("/tasks/asr-task"):
            return _FakeResponse(
                {
                    "output": {
                        "task_status": "SUCCEEDED",
                        "results": [
                            {
                                "subtask_status": "SUCCEEDED",
                                "transcription_url": "https://example.com/result.json",
                            }
                        ],
                    }
                }
            )
        return _FakeResponse({"transcripts": [{"text": "这是一段普通话口播"}]})

    client = FunAsrDemoClient(FunAsrDemoConfig("dash-key", timeout_seconds=12), opener)

    submit = client.submit("https://example.com/mandarin.mp3")
    query = client.query_task(submit["output"]["task_id"])
    result_url = find_transcription_url(query)
    transcription = client.download_transcription(result_url or "")

    submit_payload = json.loads(requests[0].data)
    assert submit_payload["model"] == "fun-asr"
    assert submit_payload["parameters"]["language_hints"] == ["zh"]
    assert "diarization_enabled" not in submit_payload["parameters"]
    assert requests[0].get_header("X-dashscope-async") == "enable"
    assert transcription["transcripts"][0]["text"] == "这是一段普通话口播"


def test_fun_asr_rejects_local_paths_and_unsupported_models() -> None:
    """验证 Fun-ASR 拒绝本地路径和首版范围外的模型版本。"""
    client = FunAsrDemoClient(FunAsrDemoConfig("dash-key"))

    with pytest.raises(FunAsrDemoError, match="公网"):
        client.submit("C:/speech.mp3")
    with pytest.raises(FunAsrDemoError, match="model 只能是"):
        client.submit("https://example.com/speech.mp3", model="fun-asr-mtl")


def test_find_transcription_url_returns_none_for_running_task() -> None:
    """验证任务未完成时不会返回转写结果 URL。"""
    assert find_transcription_url({"output": {"task_status": "RUNNING"}}) is None


def test_liveportrait_detect_and_submit_requests() -> None:
    """验证阿里云检测和提交接口使用正确端点、模型和请求头。"""
    requests: list[Request] = []

    def opener(request: Request, timeout: float):
        """模拟阿里云 HTTP 调用。

        参数:
            request: 待发送请求。
            timeout: 请求超时时间。

        返回:
            假 JSON 响应。
        """
        requests.append(request)
        assert timeout == 9
        if request.full_url.endswith("/face-detect"):
            return _FakeResponse({"output": {"pass": True, "message": ""}})
        return _FakeResponse({"output": {"task_id": "task-1", "task_status": "PENDING"}})

    client = LivePortraitDemoClient(LivePortraitDemoConfig("dash-key", timeout_seconds=9), opener)

    assert client.detect_image("https://example.com/person.png")["output"]["pass"] is True
    submit = client.submit_video("https://example.com/person.png", "https://example.com/a.wav")

    detect_payload = json.loads(requests[0].data)
    submit_payload = json.loads(requests[1].data)
    assert detect_payload["model"] == "liveportrait-detect"
    assert submit_payload["model"] == "liveportrait"
    assert requests[1].get_header("X-dashscope-async") == "enable"
    assert submit["output"]["task_id"] == "task-1"


def test_liveportrait_query_task() -> None:
    """验证阿里云任务查询接口解析任务结果。"""
    requests: list[Request] = []

    def opener(request: Request, timeout: float):
        """模拟阿里云任务查询。

        参数:
            request: 待发送请求。
            timeout: 请求超时时间。

        返回:
            假 JSON 响应。
        """
        requests.append(request)
        return _FakeResponse({"output": {"task_status": "SUCCEEDED"}})

    client = LivePortraitDemoClient(LivePortraitDemoConfig("dash-key"), opener)

    assert client.query_task("task-1")["output"]["task_status"] == "SUCCEEDED"
    assert requests[0].full_url.endswith("/tasks/task-1")


def test_liveportrait_rejects_local_paths() -> None:
    """验证阿里云 DEMO 明确拒绝本地文件路径。"""
    client = LivePortraitDemoClient(LivePortraitDemoConfig("dash-key"))

    with pytest.raises(LivePortraitDemoError, match="公网"):
        client.detect_image("C:/avatar.png")
