from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from email.utils import formatdate
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

from video_agent.runtime import resolve_executable


XFYYUN_DIALECT_ENDPOINT = "wss://iat.cn-huabei-1.xf-yun.com/v1"


class XfyunDialectDemoError(RuntimeError):
    """表示讯飞方言识别 DEMO 调用失败。"""


@dataclass(frozen=True)
class XfyunDialectDemoConfig:
    """描述讯飞方言大模型 DEMO 连接配置。"""

    app_id: str
    api_key: str
    api_secret: str
    endpoint: str = XFYYUN_DIALECT_ENDPOINT
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> XfyunDialectDemoConfig:
        """从环境变量读取讯飞方言识别 DEMO 配置。

        返回:
            可直接用于 DEMO 调用的讯飞配置。

        异常:
            XfyunDialectDemoError: 必填环境变量缺失或超时时间非法时抛出。
        """
        app_id = os.environ.get("SUPERAGENT_XFYUN_APP_ID", "").strip()
        api_key = os.environ.get("SUPERAGENT_XFYUN_API_KEY", "").strip()
        api_secret = os.environ.get("SUPERAGENT_XFYUN_API_SECRET", "").strip()
        if not app_id or not api_key or not api_secret:
            raise XfyunDialectDemoError(
                "请配置 SUPERAGENT_XFYUN_APP_ID、SUPERAGENT_XFYUN_API_KEY "
                "和 SUPERAGENT_XFYUN_API_SECRET"
            )
        timeout = float(os.environ.get("SUPERAGENT_XFYUN_TIMEOUT_SECONDS", "30"))
        if timeout <= 0:
            raise XfyunDialectDemoError("SUPERAGENT_XFYUN_TIMEOUT_SECONDS 必须大于 0")
        return cls(
            app_id=app_id,
            api_key=api_key,
            api_secret=api_secret,
            endpoint=os.environ.get("SUPERAGENT_XFYUN_ENDPOINT", XFYYUN_DIALECT_ENDPOINT),
            timeout_seconds=timeout,
        )


def build_xfyun_auth_url(
    endpoint: str, api_key: str, api_secret: str, date: str | None = None
) -> str:
    """生成讯飞 WebSocket 鉴权 URL。

    参数:
        endpoint: 讯飞 WebSocket 接口地址。
        api_key: 讯飞控制台 API Key。
        api_secret: 讯飞控制台 API Secret。
        date: 可选 RFC1123 GMT 时间；为空时使用当前时间。

    返回:
        带 `authorization`、`date` 和 `host` 查询参数的 WebSocket URL。
    """
    parsed = urlparse(endpoint)
    request_line = f"GET {parsed.path or '/'} HTTP/1.1"
    host = parsed.netloc
    request_date = date or formatdate(timeval=None, localtime=False, usegmt=True)
    signature_origin = f"host: {host}\ndate: {request_date}\n{request_line}"
    signature = base64.b64encode(
        hmac.new(
            api_secret.encode("utf-8"),
            signature_origin.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
    ).decode("utf-8")
    authorization_origin = (
        f'api_key="{api_key}", algorithm="hmac-sha256", '
        f'headers="host date request-line", signature="{signature}"'
    )
    query = urlencode(
        {
            "authorization": base64.b64encode(
                authorization_origin.encode("utf-8")
            ).decode("utf-8"),
            "date": request_date,
            "host": host,
        }
    )
    return f"{endpoint}?{query}"


def convert_to_xfyun_pcm(input_path: Path, output_path: Path) -> Path:
    """将音视频文件转换为讯飞方言识别需要的 PCM。

    参数:
        input_path: 待转换的音视频文件。
        output_path: 输出 PCM 文件路径。

    返回:
        已生成的 PCM 文件路径。

    异常:
        XfyunDialectDemoError: FFmpeg 不可用、输入不存在或转换失败时抛出。
    """
    source = input_path.expanduser().resolve()
    target = output_path.expanduser().resolve()
    if not source.is_file():
        raise XfyunDialectDemoError(f"输入文件不存在: {source}")
    ffmpeg = resolve_executable("ffmpeg")
    if not ffmpeg:
        raise XfyunDialectDemoError("未找到 FFmpeg，无法转换音频")
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(source),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-f",
        "s16le",
        "-ac",
        "1",
        "-ar",
        "16000",
        str(target),
    ]
    # 外部命令使用参数列表，避免路径、空格或用户输入引发 Shell 拼接风险。
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise XfyunDialectDemoError(f"FFmpeg 转换失败: {result.stderr.strip()}")
    return target


class XfyunDialectDemoClient:
    """通过讯飞方言大模型验证客家话识别链路。"""

    def __init__(
        self,
        config: XfyunDialectDemoConfig,
        websocket_factory: Callable[[str, float], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """初始化讯飞方言识别 DEMO 客户端。

        参数:
            config: 讯飞方言识别连接配置。
            websocket_factory: 测试时注入的 WebSocket 创建函数。
            sleep: 发送音频帧之间的等待函数。
        """
        self._config = config
        self._websocket_factory = websocket_factory
        self._sleep = sleep

    def transcribe_pcm(self, pcm_path: Path) -> dict:
        """识别 16k 单声道 PCM 文件并返回 DEMO 结果。

        参数:
            pcm_path: 已转换为 16k、16bit、单声道的 PCM 文件。

        返回:
            包含完整文本和原始响应片段的字典。

        异常:
            XfyunDialectDemoError: 依赖缺失、文件不合法或接口返回错误时抛出。
        """
        audio = pcm_path.expanduser().resolve()
        if not audio.is_file():
            raise XfyunDialectDemoError(f"PCM 文件不存在: {audio}")
        data = audio.read_bytes()
        if not data:
            raise XfyunDialectDemoError("PCM 文件为空")
        url = build_xfyun_auth_url(
            self._config.endpoint, self._config.api_key, self._config.api_secret
        )
        ws = self._create_websocket(url)
        responses: list[dict] = []
        try:
            for seq, chunk in enumerate(_chunks(data, 1280)):
                status = 0 if seq == 0 else 1
                is_last = (seq + 1) * 1280 >= len(data)
                ws.send(json.dumps(_request_frame(self._config.app_id, chunk, 2 if is_last else status, seq)))
                self._sleep(0.04)
            while True:
                event = json.loads(ws.recv())
                responses.append(event)
                header = event.get("header", {})
                if header.get("code", 0) != 0:
                    raise XfyunDialectDemoError(
                        f"讯飞识别失败: {header.get('message', event)}"
                    )
                if header.get("status") == 2:
                    break
        finally:
            close = getattr(ws, "close", None)
            if close:
                close()
        text = "".join(_extract_text(event) for event in responses)
        return {"provider": "xfyun-dialect", "text": text, "responses": responses}

    def _create_websocket(self, url: str) -> Any:
        """创建 WebSocket 连接。

        参数:
            url: 已带鉴权参数的 WebSocket URL。

        返回:
            具备 `send`、`recv` 和 `close` 方法的连接对象。

        异常:
            XfyunDialectDemoError: 未安装 websocket-client 或连接失败时抛出。
        """
        if self._websocket_factory:
            return self._websocket_factory(url, self._config.timeout_seconds)
        try:
            import websocket
        except ImportError as error:
            raise XfyunDialectDemoError(
                "请先安装 websocket-client，例如：uv pip install websocket-client"
            ) from error
        return websocket.create_connection(url, timeout=self._config.timeout_seconds)


def _chunks(data: bytes, size: int) -> list[bytes]:
    """按固定大小切分音频字节。

    参数:
        data: 待切分音频字节。
        size: 每个分片字节数。

    返回:
        音频分片列表。
    """
    return [data[index : index + size] for index in range(0, len(data), size)]


def _request_frame(app_id: str, audio: bytes, status: int, seq: int) -> dict:
    """构造讯飞方言识别请求帧。

    参数:
        app_id: 讯飞应用 ID。
        audio: 当前音频分片字节。
        status: 音频状态，0 开始、1 继续、2 结束。
        seq: 音频分片序号。

    返回:
        可 JSON 序列化的请求帧。
    """
    return {
        "header": {"app_id": app_id, "status": status},
        "parameter": {
            "iat": {
                "language": "zh_cn",
                "accent": "mulacc",
                "domain": "slm",
                "eos": 1800,
                "dwa": "wpgs",
                "result": {"encoding": "utf8", "compress": "raw", "format": "json"},
            }
        },
        "payload": {
            "audio": {
                "encoding": "raw",
                "sample_rate": 16000,
                "channels": 1,
                "bit_depth": 16,
                "status": status,
                "seq": seq,
                "audio": base64.b64encode(audio).decode("utf-8"),
            }
        },
    }


def _extract_text(event: dict) -> str:
    """从讯飞响应帧提取识别文本。

    参数:
        event: 讯飞 WebSocket 返回的 JSON 对象。

    返回:
        当前响应帧中的识别文本；没有文本时返回空字符串。
    """
    encoded = (
        event.get("payload", {})
        .get("result", {})
        .get("text", "")
    )
    if not encoded:
        return ""
    try:
        result = json.loads(base64.b64decode(encoded).decode("utf-8"))
    except (ValueError, UnicodeError, json.JSONDecodeError):
        return ""
    words = []
    for item in result.get("ws", []):
        for candidate in item.get("cw", []):
            word = candidate.get("w", "")
            if isinstance(word, str):
                words.append(word)
    return "".join(words)
