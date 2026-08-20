from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable, Iterator

from video_agent.adapters.jianying.ui_automation import (
    add_jianying_subtitle_to_timeline,
    assemble_jianying_timeline,
    check_jianying_automation_environment,
    import_jianying_media,
    import_jianying_subtitle,
)


class JianyingTaskError(RuntimeError):
    """表示可恢复剪映组装任务失败。"""


def _draft_project_path(project_name: str) -> Path:
    """解析 Windows 剪映原生草稿目录。

    参数:
        project_name: 目标草稿名称。

    返回:
        Windows 剪映标准草稿根目录下的目标草稿路径。

    异常:
        JianyingTaskError: 草稿名称不合法或无法获得本地应用数据目录时抛出。
    """
    try:
        from video_agent.adapters.jianying.version import draft_project_path

        return draft_project_path(project_name)
    except RuntimeError as exc:
        raise JianyingTaskError(str(exc)) from exc


def _draft_file_state(project_path: Path) -> dict[str, dict[str, int]]:
    """采集原生草稿关键加密文件的修改状态，不读取文件内容。

    参数:
        project_path: 目标剪映原生草稿目录。

    返回:
        以相对路径为键，包含文件大小和纳秒修改时间的状态。

    异常:
        JianyingTaskError: 草稿目录或关键文件不存在，或文件状态无法读取时抛出。
    """
    try:
        if not project_path.is_dir():
            raise JianyingTaskError(f"目标剪映原生草稿目录不存在: {project_path}")
        names = {"draft_content.json", "draft_meta_info.json"}
        state = {
            path.relative_to(project_path).as_posix(): {
                "size": (info := path.stat()).st_size,
                "mtime_ns": info.st_mtime_ns,
            }
            for path in project_path.rglob("*")
            if path.is_file() and path.name in names
        }
        if not state:
            raise JianyingTaskError(f"目标剪映原生草稿缺少关键文件: {project_path}")
        return state
    except JianyingTaskError:
        raise
    except OSError as exc:
        raise JianyingTaskError(f"无法采集剪映原生草稿文件状态: {exc}") from exc


def _draft_changed(project_path: Path, before: dict[str, object]) -> bool:
    """判断目标原生草稿至少一个关键文件是否发生变化。

    参数:
        project_path: 目标剪映原生草稿目录。
        before: 执行 UI 自动化前记录的关键文件状态。

    返回:
        至少一个关键文件状态变化时返回 True。

    异常:
        JianyingTaskError: 当前草稿文件状态无法采集时抛出。
    """
    return _draft_file_state(project_path) != before


def _now() -> str:
    """生成当前 UTC 时间文本。

    返回:
        ISO 8601 格式的当前 UTC 时间。
    """
    return datetime.now(UTC).isoformat()


def _load_manifest(
    package: Path,
) -> tuple[list[Path], Path | None, list[Path], dict[str, int]]:
    """读取并校验剪映导入包清单。

    参数:
        package: 剪映导入包目录。

    返回:
        待导入媒体路径、可选字幕路径、全部指纹文件及可编辑组装参数。

    异常:
        JianyingTaskError: 清单缺失、格式错误或引用包外文件时抛出。
    """
    manifest_path = package / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assembly: dict[str, int] = {}
        if manifest.get("version") == "2.0":
            video_items = manifest["video_clips"]
            source_audio_items = manifest.get("source_audio_clips", [])
            if source_audio_items and manifest.get("audio"):
                raise JianyingTaskError(
                    "剪映 10.7 可编辑组装暂不支持同时自动放置逐片段原声和背景音频"
                )
            media = [package / item["file"] for item in video_items]
            media.extend(package / item["file"] for item in source_audio_items)
            if audio := manifest.get("audio"):
                media.append(package / audio["file"])
            assembly = {
                "video_clip_count": len(video_items),
                "audio_clip_count": len(source_audio_items) + int(bool(manifest.get("audio"))),
            }
        else:
            media = [package / manifest["base_video"]["file"]]
            if audio := manifest.get("audio"):
                media.append(package / audio["file"])
        subtitle = package / manifest["subtitle"]["file"] if manifest.get("subtitle") else None
        referenced = [*media, *([subtitle] if subtitle else [])]
        # 清单路径只允许引用导入包内部文件，避免自动化误导入任意路径。
        if any(not path.resolve().is_relative_to(package) or not path.is_file() for path in referenced):
            raise JianyingTaskError("导入包清单引用了缺失文件或包外路径")
        return media, subtitle, [manifest_path, *referenced], assembly
    except JianyingTaskError:
        raise
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise JianyingTaskError(f"无法读取剪映导入包清单: {exc}") from exc


def _fingerprint(package: Path, paths: list[Path]) -> str:
    """计算清单及其引用文件的稳定内容指纹。

    参数:
        package: 剪映导入包目录。
        paths: 需要纳入指纹的文件路径。

    返回:
        包含相对路径和文件内容的 SHA-256 指纹。

    异常:
        JianyingTaskError: 文件读取失败时抛出。
    """
    digest = hashlib.sha256()
    try:
        for path in sorted(paths):
            digest.update(path.relative_to(package).as_posix().encode())
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
        return digest.hexdigest()
    except OSError as exc:
        raise JianyingTaskError(f"无法计算剪映导入包指纹: {exc}") from exc


def _save_state(path: Path, state: dict[str, object]) -> None:
    """原子写入剪映任务状态。

    参数:
        path: 任务状态文件路径。
        state: 需要持久化的任务状态。

    异常:
        JianyingTaskError: 状态文件无法写入时抛出。
    """
    try:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    except OSError as exc:
        raise JianyingTaskError(f"无法保存剪映任务状态: {exc}") from exc


def _load_state(
    path: Path, package: Path, project_name: str, fingerprint: str, reset: bool
) -> dict[str, object]:
    """读取并校验可恢复任务状态。

    参数:
        path: 任务状态文件路径。
        package: 当前剪映导入包绝对路径。
        project_name: 当前任务绑定的目标草稿名称。
        fingerprint: 当前导入包内容指纹。
        reset: 是否忽略已有状态。

    返回:
        可继续写入的任务状态。

    异常:
        JianyingTaskError: 状态损坏，或目标草稿、导入包内容发生变化时抛出。
    """
    if reset or not path.is_file():
        return {
            "version": "2.0",
            "package": str(package),
            "project_name": project_name,
            "fingerprint": fingerprint,
            "created_at": _now(),
            "steps": {},
        }
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or not isinstance(state.get("steps"), dict):
            raise ValueError("缺少步骤状态")
        expected = {"package": str(package), "project_name": project_name, "fingerprint": fingerprint}
        if any(state.get(key) != value for key, value in expected.items()):
            raise ValueError("目标草稿或导入包内容已变化，拒绝恢复；确认后可使用 reset 创建新任务")
        return state
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise JianyingTaskError(f"无法读取剪映任务状态: {exc}") from exc


def _process_exists(process_id: int) -> bool:
    """判断任务锁所属进程是否仍在运行。

    参数:
        process_id: 任务锁中记录的进程 ID。

    返回:
        进程仍存在时返回 True。
    """
    try:
        import psutil

        return psutil.pid_exists(process_id)
    except Exception:
        return process_id == os.getpid()


@contextmanager
def _task_lock(path: Path) -> Iterator[None]:
    """独占剪映导入包任务，并清理已退出进程留下的锁。

    参数:
        path: 任务锁文件路径。

    返回:
        控制权进入独占任务区域后无返回值。

    异常:
        JianyingTaskError: 同一导入包已有活跃任务，或锁文件无法操作时抛出。
    """
    acquired = False
    try:
        if path.is_file():
            try:
                owner = int(path.read_text(encoding="ascii"))
            except (OSError, ValueError):
                owner = -1
            if _process_exists(owner):
                raise JianyingTaskError(f"同一导入包已有任务正在执行，进程 ID: {owner}")
            path.unlink(missing_ok=True)
        # x 模式由操作系统保证原子创建，防止两个任务同时通过前置检查。
        with path.open("x", encoding="ascii") as stream:
            stream.write(str(os.getpid()))
        acquired = True
        yield
    except JianyingTaskError:
        raise
    except OSError as exc:
        raise JianyingTaskError(f"无法获取剪映任务锁: {exc}") from exc
    finally:
        try:
            if acquired and path.is_file() and path.read_text(encoding="ascii") == str(os.getpid()):
                path.unlink()
        except OSError:
            pass


def _environment_data(report: object) -> dict[str, object]:
    """将环境检查报告转换为可持久化字典。

    参数:
        report: 环境检查器返回的数据类或字典报告。

    返回:
        可写入 JSON 状态文件的环境报告。

    异常:
        JianyingTaskError: 环境报告类型不受支持时抛出。
    """
    if is_dataclass(report):
        return asdict(report)
    if isinstance(report, dict):
        return report
    raise JianyingTaskError("剪映环境检查器返回了不受支持的报告")


def _step_result_data(result: object) -> tuple[str, dict[str, object]]:
    """规范化 UI 自动化步骤返回的验证级别和结构化证据。

    参数:
        result: UI 自动化步骤返回的数据；兼容旧调用方返回 None。

    返回:
        可写入任务状态的验证级别和证据字典。

    异常:
        JianyingTaskError: 步骤返回了不合法的证据结构时抛出。
    """
    if result is None:
        return "unverified", {"reason": "operation_returned_no_evidence"}
    if not isinstance(result, dict):
        raise JianyingTaskError("剪映自动化步骤返回了不受支持的证据")
    verification = result.get("verification")
    evidence = result.get("evidence")
    allowed = {"verified", "observed", "coordinate_fallback", "unverified"}
    if verification not in allowed or not isinstance(evidence, dict):
        raise JianyingTaskError("剪映自动化步骤返回的证据结构不合法")
    return verification, evidence


def _require_project_verifier(project_name: str) -> bool:
    """拒绝在缺少当前草稿识别能力时执行危险自动化。

    参数:
        project_name: 任务要求操作的目标草稿名称。

    返回:
        本实现不会返回结果。

    异常:
        JianyingTaskError: 当前 UI 自动化层没有公开目标草稿校验能力时始终抛出。
    """
    raise JianyingTaskError(f"无法确认当前编辑器是目标草稿 {project_name}，必须提供 project_verifier")


def get_jianying_task_state(package_path: Path) -> dict[str, object]:
    """读取剪映导入任务状态，但不执行任何 UI 自动化。

    参数:
        package_path: 包含任务状态文件的剪映导入包目录。

    返回:
        已保存的剪映任务状态。

    异常:
        JianyingTaskError: 状态文件不存在或损坏时抛出。
    """
    state_path = package_path.resolve() / ".jianying-task.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or not isinstance(state.get("steps"), dict):
            raise ValueError("缺少步骤状态")
        return state
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise JianyingTaskError(f"无法读取剪映任务状态: {exc}") from exc


def run_jianying_import_task(
    package_path: Path,
    project_name: str,
    reset: bool = False,
    *,
    project_verifier: Callable[[str], bool] = _require_project_verifier,
    environment_checker: Callable[[], object] = check_jianying_automation_environment,
    draft_path_resolver: Callable[[str], Path] = _draft_project_path,
    draft_state_reader: Callable[[Path], dict[str, object]] = _draft_file_state,
    draft_change_checker: Callable[[Path, dict[str, object]], bool] = _draft_changed,
    draft_change_timeout: float = 10.0,
) -> dict[str, object]:
    """执行或恢复绑定到明确目标草稿的剪映导入任务。

    参数:
        package_path: `prepare-jianying` 生成的导入包目录。
        project_name: 必须由当前编辑器校验通过的目标草稿名称。
        reset: 是否清除既有进度并从第一步重新执行。
        project_verifier: 校验当前编辑器是否为目标草稿的函数。
        environment_checker: 返回剪映自动化兼容性报告的环境检查函数。
        draft_path_resolver: 根据目标草稿名称解析原生草稿目录的函数。
        draft_state_reader: 读取原生草稿关键文件修改状态的函数。
        draft_change_checker: 判断原生草稿关键文件是否发生变化的函数。
        draft_change_timeout: 等待剪映保存草稿文件变化的最长秒数。

    返回:
        包含目标草稿、环境报告和各步骤状态的任务状态。

    异常:
        JianyingTaskError: 目标草稿不符、环境不兼容、任务冲突或自动化步骤失败时抛出。
    """
    project_name = project_name.strip()
    if not project_name:
        raise JianyingTaskError("必须绑定非空目标草稿名称")
    package = package_path.resolve()
    media, subtitle, fingerprint_paths, assembly = _load_manifest(package)
    fingerprint = _fingerprint(package, fingerprint_paths)
    state_path = package / ".jianying-task.json"
    with _task_lock(package / ".jianying-task.lock"):
        state = _load_state(state_path, package, project_name, fingerprint, reset)
        try:
            report = _environment_data(environment_checker())
        except JianyingTaskError:
            raise
        except Exception as exc:
            raise JianyingTaskError(f"剪映自动化环境检查失败: {exc}") from exc
        state["environment"] = report
        state["environment_checked_at"] = _now()
        _save_state(state_path, state)
        if not report.get("compatible"):
            raise JianyingTaskError(f"剪映自动化环境不兼容: {report.get('issues', [])}")
        try:
            verified = project_verifier(project_name)
        except JianyingTaskError:
            raise
        except Exception as exc:
            raise JianyingTaskError(f"目标草稿校验失败: {exc}") from exc
        if not verified:
            raise JianyingTaskError(f"当前编辑器不是目标草稿: {project_name}")

        steps: list[tuple[str, Callable[[], object]]] = [("import_media", lambda: import_jianying_media(media))]
        if subtitle:
            steps.append(("import_subtitle", lambda: import_jianying_subtitle(subtitle)))
        steps.append(
            (
                "assemble_timeline",
                (
                    lambda: assemble_jianying_timeline(**assembly)
                    if assembly
                    else assemble_jianying_timeline()
                ),
            )
        )
        if subtitle:
            steps.append(("add_subtitle", add_jianying_subtitle_to_timeline))
        records = state["steps"]
        if state.get("completed_at") and all(records.get(name, {}).get("status") == "completed" for name, _ in steps):
            return state
        try:
            project_path = draft_path_resolver(project_name)
            if "draft_files_before" not in state:
                state["draft_files_before"] = draft_state_reader(project_path)
                state["draft_project_path"] = str(project_path)
                _save_state(state_path, state)
        except JianyingTaskError:
            raise
        except Exception as exc:
            raise JianyingTaskError(f"无法记录剪映原生草稿文件状态: {exc}") from exc
        for name, operation in steps:
            if records.get(name, {}).get("status") == "completed":
                continue
            record = records.setdefault(name, {"attempts": 0})
            record.update(
                status="running",
                attempts=record["attempts"] + 1,
                started_at=_now(),
                error=None,
                verification=None,
                evidence=None,
            )
            _save_state(state_path, state)
            try:
                verification, evidence = _step_result_data(operation())
            except Exception as exc:
                # 编排层记录任何步骤异常，避免恢复时误判运行状态。
                record.update(status="failed", error=str(exc), finished_at=_now())
                _save_state(state_path, state)
                raise JianyingTaskError(f"剪映任务步骤 {name} 失败: {exc}") from exc
            record.update(
                status="completed",
                verification=verification,
                evidence=evidence,
                finished_at=_now(),
            )
            _save_state(state_path, state)
        postcondition = state.setdefault("draft_postcondition", {})
        postcondition.update(status="running", checked_at=_now(), error=None)
        _save_state(state_path, state)
        deadline = time.monotonic() + max(0, draft_change_timeout)
        while True:
            try:
                changed = draft_change_checker(project_path, state["draft_files_before"])
            except Exception as exc:
                postcondition.update(status="failed", error=str(exc), checked_at=_now())
                _save_state(state_path, state)
                raise JianyingTaskError(f"无法验证剪映原生草稿修改状态: {exc}") from exc
            if changed:
                break
            if time.monotonic() >= deadline:
                postcondition.update(status="failed", error="关键草稿文件未发生变化", checked_at=_now())
                _save_state(state_path, state)
                raise JianyingTaskError("剪映任务后置条件失败: 关键草稿文件未发生变化")
            time.sleep(min(0.25, max(0, deadline - time.monotonic())))
        postcondition.update(
            status="completed",
            verification="verified",
            evidence={"draft_files_changed": True},
            checked_at=_now(),
        )
        state["completed_at"] = _now()
        _save_state(state_path, state)
        return state
