from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable
from typing import Any, TextIO

from video_agent.mcp import server
from video_agent.runtime import apply_desktop_environment


class DesktopBridge:
    """把桌面端JSON请求映射到现有Video Agent领域工具。"""

    def __init__(self, backend: object = server) -> None:
        """初始化桌面桥接分派器。

        参数:
            backend: 提供项目、任务、剪辑和剪映工具函数的后端模块。
        """
        self._backend = backend
        self._handlers: dict[str, Callable[..., dict]] = {
            "project.create": backend.project_create,
            "project.scan": backend.project_scan_materials,
            "project.analyze": backend.project_analyze_materials,
            "project.analysis_report": backend.project_get_analysis_report,
            "task.status": backend.task_get_status,
            "task.cancel": backend.task_cancel,
            "edit.create_logical": backend.edit_create_logical,
            "edit.revise": backend.edit_revise,
            "edit.render_preview": backend.edit_render_preview,
            "edit.export_jianying": backend.edit_export_jianying,
        }

    @property
    def methods(self) -> tuple[str, ...]:
        """返回桌面协议当前允许调用的方法名。"""
        return tuple(sorted(("health", *self._handlers)))

    def dispatch(self, method: str, params: dict[str, Any]) -> dict:
        """执行一个已经通过协议层校验的桌面请求。

        参数:
            method: 桌面协议方法名。
            params: 传给领域工具的业务参数。

        返回:
            可JSON序列化的领域结果。

        异常:
            ValueError: 方法不存在或参数结构不合法时抛出。
        """
        if method == "health":
            if params:
                raise ValueError("health 不接受业务参数")
            return {"protocol_version": 1, "methods": list(self.methods)}
        handler = self._handlers.get(method)
        if handler is None:
            raise ValueError(f"不支持的桌面方法: {method}")
        return handler(**params)

    def handle_request(self, request: object) -> dict:
        """校验并处理一条桌面JSON请求，统一封装成功或失败响应。

        参数:
            request: 反序列化后的请求对象。

        返回:
            包含请求ID、成功标记以及结果或安全错误的响应。
        """
        request_id = request.get("id") if isinstance(request, dict) else None
        try:
            if not isinstance(request, dict):
                raise ValueError("桌面请求必须是JSON对象")
            method = request.get("method")
            params = request.get("params", {})
            if not isinstance(request_id, str) or not request_id.strip():
                raise ValueError("桌面请求id不能为空")
            if not isinstance(method, str) or not method.strip():
                raise ValueError("桌面请求method不能为空")
            if not isinstance(params, dict):
                raise ValueError("桌面请求params必须是JSON对象")
            return {
                "id": request_id,
                "ok": True,
                "result": self.dispatch(method, params),
            }
        except Exception as error:
            message = (
                self._backend._safe_error_message(error)
                if hasattr(self._backend, "_safe_error_message")
                else str(error)
            )
            return {
                "id": request_id,
                "ok": False,
                "error": {"type": type(error).__name__, "message": message},
            }


def serve(
    input_stream: Iterable[str], output_stream: TextIO, bridge: DesktopBridge
) -> None:
    """持续处理按行分隔的桌面JSON请求。

    参数:
        input_stream: 提供UTF-8 JSON行的输入流。
        output_stream: 接收UTF-8 JSON响应行的输出流。
        bridge: 执行业务分派的桌面桥接器。
    """
    for line in input_stream:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as error:
            response = {
                "id": None,
                "ok": False,
                "error": {"type": type(error).__name__, "message": "桌面请求不是有效JSON"},
            }
        else:
            response = bridge.handle_request(request)
        output_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
        output_stream.flush()


def main() -> None:
    """应用安装版环境并启动桌面JSON行桥接服务。"""
    apply_desktop_environment()
    serve(sys.stdin, sys.stdout, DesktopBridge())


if __name__ == "__main__":
    main()
