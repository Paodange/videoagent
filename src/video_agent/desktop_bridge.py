from __future__ import annotations

import json
import sys
import threading
import uuid
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, TextIO

from video_agent.mcp import server
from video_agent.adapters.jianying import run_jianying_import_task
from video_agent.desktop_settings import (
    authorize_desktop_workspace,
    complete_desktop_requirements,
    get_desktop_model_settings,
    parse_desktop_edit_revision,
    parse_desktop_generation_requirement,
    test_desktop_model_settings,
    update_desktop_model_settings,
)
from video_agent.runtime import apply_desktop_environment


class DesktopBridge:
    """把桌面端JSON请求映射到现有Video Agent领域工具。"""

    def __init__(
        self,
        backend: object = server,
        jianying_runner: Callable[..., dict] = run_jianying_import_task,
    ) -> None:
        """初始化桌面桥接分派器。

        参数:
            backend: 提供项目、任务、剪辑和剪映工具函数的后端模块。
            jianying_runner: 执行剪映UI自动化导入的任务函数。
        """
        self._backend = backend
        self._jianying_runner = jianying_runner
        self._jianying_jobs: dict[str, dict[str, Any]] = {}
        self._jianying_jobs_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="jianying-import"
        )
        self._handlers: dict[str, Callable[..., dict]] = {
            "project.create": backend.project_create,
            "project.scan": backend.project_scan_materials,
            "project.analyze": backend.project_analyze_materials,
            "project.analysis_report": backend.project_get_analysis_report,
            "project.analysis_status": backend.project_get_material_analysis_status,
            "project.transcripts": backend.project_get_material_transcripts,
            "project.update_transcript": backend.project_update_transcript_span,
            "project.suggest_creation": backend.project_suggest_creation,
            "task.status": backend.task_get_status,
            "task.cancel": backend.task_cancel,
            "edit.create_logical": backend.edit_create_logical,
            "edit.plan_logical": backend.edit_plan_logical,
            "edit.create_from_plan": backend.edit_create_from_logical_plan,
            "edit.revise": backend.edit_revise,
            "edit.render_preview": backend.edit_render_preview,
            "edit.export_jianying": backend.edit_export_jianying,
        }

    @property
    def methods(self) -> tuple[str, ...]:
        """返回桌面协议当前允许调用的方法名。"""
        return tuple(
            sorted(
                (
                    "health",
                    "config.get",
                    "config.authorize_workspace",
                    "config.test_model",
                    "config.update",
                    "ai.complete_requirements",
                    "ai.parse_generation_requirement",
                    "ai.parse_edit_revision",
                    "material_library.list",
                    "material_library.activate",
                    "material_library.relink",
                    "project.find_by_materials",
                    "jianying.import.start",
                    "jianying.import.status",
                    *self._handlers,
                )
            )
        )

    def dispatch(
        self,
        method: str,
        params: dict[str, Any],
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        """执行一个已经通过协议层校验的桌面请求。

        参数:
            method: 桌面协议方法名。
            params: 传给领域工具的业务参数。
            progress_callback: 可选的同请求增量事件接收函数。

        返回:
            可JSON序列化的领域结果。

        异常:
            ValueError: 方法不存在或参数结构不合法时抛出。
        """
        if method == "health":
            if params:
                raise ValueError("health 不接受业务参数")
            return {"protocol_version": 1, "methods": list(self.methods)}
        if method == "config.get":
            if params:
                raise ValueError("config.get 不接受业务参数")
            return get_desktop_model_settings()
        if method == "config.authorize_workspace":
            materials_dir = params.get("materials_dir")
            output_dir = params.get("output_dir")
            if not isinstance(materials_dir, str) or not isinstance(output_dir, str):
                raise ValueError("materials_dir 和 output_dir 必须是字符串")
            return authorize_desktop_workspace(materials_dir, output_dir)
        if method in {"config.update", "config.test_model"}:
            settings = params.get("settings")
            if not isinstance(settings, dict):
                raise ValueError("settings 必须是JSON对象")
            return (
                update_desktop_model_settings(settings)
                if method == "config.update"
                else test_desktop_model_settings(settings)
            )
        if method == "ai.complete_requirements":
            requirement = params.get("requirement")
            theme = params.get("theme")
            narrative = params.get("narrative")
            target_duration_ms = params.get("target_duration_ms")
            if not all(
                isinstance(item, str) for item in (requirement, theme, narrative)
            ):
                raise ValueError("requirement、theme 和 narrative 必须是字符串")
            if isinstance(target_duration_ms, bool) or not isinstance(
                target_duration_ms, int
            ):
                raise ValueError("target_duration_ms 必须是整数")
            return complete_desktop_requirements(
                requirement, theme, target_duration_ms, narrative
            )
        if method == "ai.parse_generation_requirement":
            requirement = params.get("requirement")
            theme = params.get("theme")
            narrative = params.get("narrative")
            target_duration_ms = params.get("target_duration_ms")
            if not all(
                isinstance(item, str) for item in (requirement, theme, narrative)
            ):
                raise ValueError("requirement、theme 和 narrative 必须是字符串")
            if isinstance(target_duration_ms, bool) or not isinstance(
                target_duration_ms, int
            ):
                raise ValueError("target_duration_ms 必须是整数")
            if progress_callback is not None:
                return parse_desktop_generation_requirement(
                    requirement,
                    theme,
                    target_duration_ms,
                    narrative,
                    progress_callback=progress_callback,
                )
            return parse_desktop_generation_requirement(
                requirement, theme, target_duration_ms, narrative
            )
        if method == "ai.parse_edit_revision":
            instruction = params.get("instruction")
            clips = params.get("clips")
            current = params.get("current")
            if not isinstance(instruction, str):
                raise ValueError("instruction必须是字符串")
            if not isinstance(clips, list) or not all(
                isinstance(item, dict) for item in clips
            ):
                raise ValueError("clips必须是JSON对象数组")
            if not isinstance(current, dict):
                raise ValueError("current必须是JSON对象")
            return parse_desktop_edit_revision(instruction, clips, current)
        if method == "project.find_by_materials":
            materials_dir = params.get("materials_dir")
            if not isinstance(materials_dir, str) or not materials_dir.strip():
                raise ValueError("materials_dir 不能为空")
            return {"project": self._find_project_by_materials(Path(materials_dir))}
        if method == "material_library.list":
            if params:
                raise ValueError("material_library.list 不接受业务参数")
            return self._list_material_library()
        if method == "material_library.activate":
            project_id = params.get("project_id")
            if not isinstance(project_id, str) or not project_id.strip():
                raise ValueError("project_id 不能为空")
            return {"project": self._backend._authorized_project(project_id)}
        if method == "material_library.relink":
            project_id = params.get("project_id")
            materials_dir = params.get("materials_dir")
            output_dir = params.get("output_dir")
            if not all(
                isinstance(item, str) and item.strip()
                for item in (project_id, materials_dir, output_dir)
            ):
                raise ValueError("project_id、materials_dir 和 output_dir 不能为空")
            return self._relink_material_folder(
                project_id, Path(materials_dir), Path(output_dir)
            )
        if method == "jianying.import.start":
            return self._start_jianying_import(params)
        if method == "jianying.import.status":
            return self._get_jianying_import_status(params)
        handler = self._handlers.get(method)
        if handler is None:
            raise ValueError(f"不支持的桌面方法: {method}")
        return handler(**params)

    def _start_jianying_import(self, params: dict[str, Any]) -> dict:
        """创建后台剪映UI自动化任务，使桌面协议仍可查询状态。

        参数:
            params: 包含导入包路径、目标草稿名和可选重置标记的请求参数。

        返回:
            已进入排队状态的桌面导入任务。

        异常:
            ValueError: 导入包路径或目标草稿名为空时抛出。
        """
        package_path = params.get("package_path")
        project_name = params.get("project_name")
        reset = params.get("reset", False)
        if not isinstance(package_path, str) or not package_path.strip():
            raise ValueError("package_path 不能为空")
        if not isinstance(project_name, str) or not project_name.strip():
            raise ValueError("project_name 不能为空")
        if not isinstance(reset, bool):
            raise ValueError("reset 必须是布尔值")
        job_id = f"jianying_{uuid.uuid4().hex}"
        job = {
            "id": job_id,
            "status": "queued",
            "message": "剪映导入任务已排队",
            "project_name": project_name.strip(),
        }
        with self._jianying_jobs_lock:
            self._jianying_jobs[job_id] = job
        self._executor.submit(
            self._run_jianying_import,
            job_id,
            Path(package_path),
            project_name.strip(),
            reset,
        )
        return job.copy()

    def _run_jianying_import(
        self, job_id: str, package_path: Path, project_name: str, reset: bool
    ) -> None:
        """执行后台剪映导入并记录结构化完成或失败状态。

        参数:
            job_id: 桌面导入任务ID。
            package_path: 已生成的剪映导入包目录。
            project_name: 用户确认的目标剪映草稿名称。
            reset: 是否丢弃既有导入进度重新执行。
        """
        self._update_jianying_job(
            job_id, status="running", message="正在执行剪映UI自动化"
        )
        try:
            result = self._jianying_runner(package_path, project_name, reset=reset)
        except Exception as error:
            message = (
                self._backend._safe_error_message(error)
                if hasattr(self._backend, "_safe_error_message")
                else str(error)
            )
            self._update_jianying_job(job_id, status="failed", message=message)
        else:
            self._update_jianying_job(
                job_id,
                status="completed",
                message="剪映导入完成",
                result=result,
            )

    def _update_jianying_job(self, job_id: str, **changes: Any) -> None:
        """线程安全地更新剪映桌面任务。

        参数:
            job_id: 待更新的桌面导入任务ID。
            changes: 待合并到任务记录的状态字段。
        """
        with self._jianying_jobs_lock:
            self._jianying_jobs[job_id].update(changes)

    def _get_jianying_import_status(self, params: dict[str, Any]) -> dict:
        """查询后台剪映UI自动化任务状态。

        参数:
            params: 包含桌面导入任务ID的请求参数。

        返回:
            当前任务状态的副本。

        异常:
            ValueError: 任务ID为空或不存在时抛出。
        """
        job_id = params.get("job_id")
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("job_id 不能为空")
        with self._jianying_jobs_lock:
            job = self._jianying_jobs.get(job_id)
            if job is None:
                raise ValueError(f"剪映导入任务不存在: {job_id}")
            return job.copy()

    def _find_project_by_materials(self, materials_dir: Path) -> dict | None:
        """查找已授权同一素材目录的最新项目，供桌面端复用分析缓存。

        参数:
            materials_dir: 用户本次选择的素材目录。

        返回:
            最近更新且授权仍有效的项目记录；没有匹配项目时返回None。
        """
        target = materials_dir.resolve()
        projects = sorted(
            self._backend._list_records("projects"),
            key=lambda item: item.get("updated_at", item.get("created_at", "")),
            reverse=True,
        )
        for project in projects:
            if Path(project.get("materials_dir", "")).resolve() != target:
                continue
            try:
                return self._backend._authorized_project(project["id"])
            except ValueError:
                # 同一素材的旧项目可能绑定了已撤销输出目录，跳过后创建当前授权项目。
                continue
        return None

    def _list_material_library(self) -> dict:
        """汇总所有历史素材目录、视频分析状态和本地文件可用性。

        返回:
            按最近更新时间倒序排列的素材目录及其视频记录。

        异常:
            OSError: 持久化记录或本地文件状态无法读取时抛出。
        """
        projects = sorted(
            self._backend._list_records("projects"),
            key=lambda item: item.get("updated_at", item.get("created_at", "")),
            reverse=True,
        )
        material_indexes = {
            item.get("id"): item for item in self._backend._list_records("materials")
        }
        seen_paths: set[str] = set()
        folders: list[dict[str, Any]] = []
        for project in projects:
            project_id = project.get("id")
            raw_path = project.get("materials_dir")
            if not isinstance(project_id, str) or not isinstance(raw_path, str):
                continue
            path = Path(raw_path)
            path_key = str(path.resolve(strict=False)).casefold()
            if path_key in seen_paths:
                continue
            seen_paths.add(path_key)
            folder_available = path.is_dir()
            status_by_id: dict[str, dict] = {}
            if folder_available:
                try:
                    status = self._backend.project_get_material_analysis_status(
                        project_id, enable_transcription=True, enable_vision=False
                    )
                    status_by_id = {
                        item["material_id"]: item for item in status.get("materials", [])
                    }
                except (OSError, ValueError):
                    # 素材库仍应展示授权失效或索引损坏的历史记录，具体项目操作时再报错。
                    status_by_id = {}
            videos = []
            for material in material_indexes.get(project_id, {}).get("materials", []):
                source = Path(material.get("path", ""))
                exists = folder_available and source.is_file()
                changed = exists and (
                    material.get("mtime_ns") is not None
                    and source.stat().st_mtime_ns != material.get("mtime_ns")
                )
                analysis = status_by_id.get(material.get("id"), {})
                availability = "missing" if not exists else "changed" if changed else "available"
                videos.append(
                    {
                        **analysis,
                        "material_id": material.get("id"),
                        "relative_path": material.get("relative_path", source.name),
                        "duration_ms": material.get("duration_ms") or 0,
                        "content_sha256": material.get("content_sha256"),
                        "availability": availability,
                        "status": analysis.get("status", "missing" if not exists else "needs_analysis"),
                    }
                )
            folders.append(
                {
                    "project_id": project_id,
                    "name": path.name or str(path),
                    "path": str(path),
                    "availability": "available" if folder_available else "missing",
                    "updated_at": project.get("updated_at", project.get("created_at")),
                    "videos": videos,
                    "summary": {
                        "total": len(videos),
                        "available": sum(item["availability"] == "available" for item in videos),
                        "changed": sum(item["availability"] == "changed" for item in videos),
                        "missing": sum(item["availability"] == "missing" for item in videos),
                        "analyzed": sum(item.get("status") == "completed" for item in videos),
                    },
                }
            )
        return {
            "folders": folders,
            "summary": {
                "folders": len(folders),
                "videos": sum(len(folder["videos"]) for folder in folders),
                "missing": sum(folder["summary"]["missing"] for folder in folders),
            },
        }

    def _relink_material_folder(
        self, project_id: str, materials_dir: Path, output_dir: Path
    ) -> dict:
        """把丢失素材目录重新绑定到用户确认的新目录并保留原分析记录。

        参数:
            project_id: 待重新绑定的历史项目ID。
            materials_dir: 用户重新定位后的现有素材目录。
            output_dir: 桌面应用持续使用的输出目录。

        返回:
            更新后的项目记录。

        异常:
            ValueError: 项目不存在、目录无效或授权记录不可信时抛出。
            OSError: 目录或持久化记录无法读取写入时抛出。
        """
        if not materials_dir.is_dir():
            raise ValueError(f"重新定位的素材目录不存在: {materials_dir}")
        authorize_desktop_workspace(str(materials_dir), str(output_dir))
        project = next(
            (
                item
                for item in self._backend._list_records("projects")
                if item.get("id") == project_id
            ),
            None,
        )
        if project is None:
            raise ValueError(f"项目记录不存在: {project_id}")
        target = materials_dir.resolve()
        output = output_dir.resolve()
        project.update(materials_dir=str(target), output_dir=str(output))
        self._backend._write("projects", project)
        self._backend._write(
            "project_authorizations",
            {
                "id": project_id,
                "materials_dir": str(target),
                "output_dir": str(output),
                "finished_videos_dir": project.get("finished_videos_dir"),
                "allow_remote_visual_analysis": project.get(
                    "allow_remote_visual_analysis", False
                ),
            },
        )
        try:
            index = next(
                item
                for item in self._backend._list_records("materials")
                if item.get("id") == project_id
            )
        except StopIteration:
            index = None
        if index is not None:
            for material in index.get("materials", []):
                relative_path = material.get("relative_path")
                if isinstance(relative_path, str):
                    material["path"] = str(target / Path(relative_path))
            self._backend._write("materials", index)
        return self._backend._authorized_project(project_id)

    def handle_request(
        self,
        request: object,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        """校验并处理一条桌面JSON请求，统一封装成功或失败响应。

        参数:
            request: 反序列化后的请求对象。
            progress_callback: 可选的桌面协议增量事件接收函数。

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
            scope_factory = getattr(self._backend, "agent_progress_scope", None)
            scope = (
                scope_factory(progress_callback)
                if progress_callback is not None and callable(scope_factory)
                else nullcontext()
            )
            with scope:
                result = self.dispatch(method, params, progress_callback)
            return {"id": request_id, "ok": True, "result": result}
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
                "error": {
                    "type": type(error).__name__,
                    "message": "桌面请求不是有效JSON",
                },
            }
        else:
            request_id = request.get("id") if isinstance(request, dict) else None

            def emit_progress(event: dict) -> None:
                """把领域层进度立即写为同请求ID的增量协议消息。

                参数:
                    event: 不包含私密推理的阶段、标题和说明。
                """
                output_stream.write(
                    json.dumps(
                        {"id": request_id, "event": event}, ensure_ascii=False
                    )
                    + "\n"
                )
                output_stream.flush()

            streaming = isinstance(request, dict) and request.get("stream") is True
            response = bridge.handle_request(
                request, emit_progress if streaming else None
            )
        output_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
        output_stream.flush()


def main() -> None:
    """应用安装版环境，固定 UTF-8 通信编码并启动桌面 JSON 行桥接服务。"""
    apply_desktop_environment()
    # PyInstaller 的 Windows 控制台程序会继承系统代码页，必须显式固定编码，
    # 否则 WPF 按 UTF-8 读取桥接响应时会把中文消息显示为乱码。
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    serve(sys.stdin, sys.stdout, DesktopBridge())


if __name__ == "__main__":
    main()
