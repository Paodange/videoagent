import json
import os
from pathlib import Path

import pytest

from video_agent.adapters.jianying import (
    JianyingAutomationError,
    JianyingTaskError,
    get_jianying_task_state,
    run_jianying_import_task,
)


def _create_package(path: Path, subtitle: bool = True) -> Path:
    """创建最小剪映导入包。

    参数:
        path: 导入包输出目录。
        subtitle: 是否在导入包中包含字幕。

    返回:
        创建完成的导入包目录。
    """
    path.mkdir()
    (path / "video-base.mp4").write_bytes(b"video")
    (path / "background-audio.wav").write_bytes(b"audio")
    manifest: dict[str, object] = {
        "base_video": {"file": "video-base.mp4"},
        "audio": {"file": "background-audio.wav"},
    }
    if subtitle:
        (path / "subtitles.srt").write_text("subtitle", encoding="utf-8")
        manifest["subtitle"] = {"file": "subtitles.srt"}
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _create_editable_package(path: Path) -> Path:
    """创建包含独立视频片段、逐片段原声和字幕的 2.0 导入包。

    参数:
        path: 导入包输出目录。

    返回:
        创建完成的可编辑导入包目录。
    """
    path.mkdir()
    files = [
        "video/001-first.mp4",
        "video/002-second.mp4",
        "audio/001-first-source.wav",
        "audio/002-second-source.wav",
    ]
    for name in files:
        target = path / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(name.encode())
    (path / "subtitles.srt").write_text("subtitle", encoding="utf-8")
    manifest = {
        "version": "2.0",
        "video_clips": [
            {"id": "first", "file": files[0]},
            {"id": "second", "file": files[1]},
        ],
        "source_audio_clips": [
            {"id": "first-audio", "video_clip_id": "first", "file": files[2]},
            {"id": "second-audio", "video_clip_id": "second", "file": files[3]},
        ],
        "subtitle": {"file": "subtitles.srt"},
    }
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _run(package: Path, **kwargs) -> dict[str, object]:
    """使用兼容环境和目标草稿校验器运行测试任务。

    参数:
        package: 待运行的剪映导入包目录。
        kwargs: 需要覆盖的任务运行参数。

    返回:
        剪映任务状态。
    """
    options = {
        "project_verifier": lambda name: name == "目标草稿",
        "environment_checker": lambda: {"compatible": True, "issues": []},
        "draft_path_resolver": lambda name: package / name,
        "draft_state_reader": lambda path: {"draft_content.json": {"size": 1, "mtime_ns": 1}},
        "draft_change_checker": lambda path, before: True,
        "draft_change_timeout": 0,
    }
    options.update(kwargs)
    return run_jianying_import_task(package, "目标草稿", **options)


def test_task_resumes_after_failed_step(tmp_path: Path, monkeypatch) -> None:
    """验证任务失败后能够跳过已完成步骤并继续执行。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package")
    calls: list[str] = []
    failed = True

    def import_media(files: list[Path]) -> None:
        """记录媒体导入调用。

        参数:
            files: 待导入媒体路径。
        """
        calls.append("import_media")

    def import_subtitle(path: Path) -> None:
        """首次调用模拟字幕导入失败。

        参数:
            path: 待导入字幕路径。
        """
        nonlocal failed
        calls.append("import_subtitle")
        if failed:
            failed = False
            raise JianyingAutomationError("模拟失败")

    monkeypatch.setattr("video_agent.adapters.jianying.task.import_jianying_media", import_media)
    monkeypatch.setattr("video_agent.adapters.jianying.task.import_jianying_subtitle", import_subtitle)
    monkeypatch.setattr("video_agent.adapters.jianying.task.assemble_jianying_timeline", lambda: calls.append("assemble"))
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.add_jianying_subtitle_to_timeline",
        lambda: calls.append("add_subtitle"),
    )

    with pytest.raises(JianyingTaskError, match="import_subtitle"):
        _run(package)
    state = _run(package)

    assert calls == ["import_media", "import_subtitle", "import_subtitle", "assemble", "add_subtitle"]
    assert state["steps"]["import_media"]["attempts"] == 1
    assert state["steps"]["import_subtitle"]["attempts"] == 2
    assert state["project_name"] == "目标草稿"
    assert state["fingerprint"]
    assert all(step["status"] == "completed" for step in state["steps"].values())
    assert all(step["verification"] == "unverified" for step in state["steps"].values())
    assert state["draft_postcondition"]["verification"] == "verified"


def test_task_imports_and_assembles_editable_video_audio_clips(
    tmp_path: Path, monkeypatch
) -> None:
    """验证 2.0 导入包按独立视频和原声数量驱动可编辑组装。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_editable_package(tmp_path / "package")
    imported: list[str] = []
    assembly: list[dict[str, int]] = []
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: imported.extend(path.name for path in files),
    )
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.assemble_jianying_timeline",
        lambda **kwargs: assembly.append(kwargs),
    )
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_subtitle", lambda path: None
    )
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.add_jianying_subtitle_to_timeline", lambda: None
    )

    _run(package)

    assert imported == [
        "001-first.mp4",
        "002-second.mp4",
        "001-first-source.wav",
        "002-second-source.wav",
    ]
    assert assembly == [{"video_clip_count": 2, "audio_clip_count": 2}]


def test_task_rejects_source_audio_and_background_mix_for_editable_package(
    tmp_path: Path,
) -> None:
    """验证 2.0 可编辑组装拒绝无法可靠自动对齐的原声与背景音频组合。

    参数:
        tmp_path: pytest 提供的临时目录。

    异常:
        JianyingTaskError: 清单同时包含逐片段原声和背景音频时抛出。
    """
    package = _create_editable_package(tmp_path / "package")
    background = package / "background-audio.wav"
    background.write_bytes(b"audio")
    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["audio"] = {"file": background.name}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(JianyingTaskError, match="逐片段原声和背景音频"):
        _run(package)


def test_task_rejects_manifest_path_outside_package(tmp_path: Path) -> None:
    """验证任务拒绝导入包外的清单文件路径。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"video")
    manifest = {"base_video": {"file": "../outside.mp4"}}
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(JianyingTaskError, match="包外路径"):
        _run(package)


def test_task_skips_subtitle_steps_without_subtitle(tmp_path: Path, monkeypatch) -> None:
    """验证无字幕导入包只执行媒体导入和时间线组装。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    calls: list[str] = []
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: calls.append("import_media"),
    )
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.assemble_jianying_timeline",
        lambda: calls.append("assemble"),
    )

    state = _run(package)

    assert calls == ["import_media", "assemble"]
    assert list(state["steps"]) == ["import_media", "assemble_timeline"]


def test_task_records_unexpected_step_error(tmp_path: Path, monkeypatch) -> None:
    """验证未预期的步骤异常也会记录为失败状态。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: (_ for _ in ()).throw(RuntimeError("未知错误")),
    )

    with pytest.raises(JianyingTaskError, match="未知错误"):
        _run(package)

    state = json.loads((package / ".jianying-task.json").read_text(encoding="utf-8"))
    assert state["steps"]["import_media"]["status"] == "failed"
    assert state["steps"]["import_media"]["error"] == "未知错误"


def test_task_saves_structured_step_evidence(tmp_path: Path, monkeypatch) -> None:
    """验证任务状态保存 UI 步骤返回的结构化证据和验证级别。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: {
            "operation": "import_media",
            "verification": "observed",
            "evidence": {"file_dialog_closed": True},
        },
    )
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.assemble_jianying_timeline",
        lambda: {
            "operation": "assemble_timeline",
            "verification": "coordinate_fallback",
            "evidence": {"coordinate_fallback": True},
        },
    )

    state = _run(package)

    assert state["steps"]["import_media"]["verification"] == "observed"
    assert state["steps"]["import_media"]["evidence"]["file_dialog_closed"] is True
    assert state["steps"]["assemble_timeline"]["verification"] == "coordinate_fallback"
    assert state["draft_postcondition"]["evidence"] == {"draft_files_changed": True}


def test_task_rejects_invalid_step_evidence(tmp_path: Path, monkeypatch) -> None:
    """验证任务拒绝将不合法步骤证据记录为成功。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: {"verification": "verified"},
    )

    with pytest.raises(JianyingTaskError, match="证据结构不合法"):
        _run(package)

    state = get_jianying_task_state(package)
    assert state["steps"]["import_media"]["status"] == "failed"


def test_task_rejects_unknown_verification_level(tmp_path: Path, monkeypatch) -> None:
    """验证任务拒绝 UI 步骤伪造未定义的验证级别。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: {"verification": "certainly_verified", "evidence": {}},
    )

    with pytest.raises(JianyingTaskError, match="证据结构不合法"):
        _run(package)

    state = get_jianying_task_state(package)
    assert state["steps"]["import_media"]["status"] == "failed"


def test_task_rejects_invalid_saved_state(tmp_path: Path) -> None:
    """验证任务拒绝结构损坏的已有状态。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    (package / ".jianying-task.json").write_text('{"steps": []}', encoding="utf-8")

    with pytest.raises(JianyingTaskError, match="缺少步骤状态"):
        _run(package)


def test_get_task_state_does_not_execute_steps(tmp_path: Path, monkeypatch) -> None:
    """验证状态查询不会触发 UI 自动化步骤。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    state = {"version": "2.0", "package": str(package.resolve()), "steps": {"import_media": {"status": "failed"}}}
    (package / ".jianying-task.json").write_text(json.dumps(state), encoding="utf-8")
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: pytest.fail("状态查询不应执行 UI 自动化"),
    )

    assert get_jianying_task_state(package) == state


def test_task_rejects_changed_package_when_resuming(tmp_path: Path, monkeypatch) -> None:
    """验证导入包引用文件变化后任务拒绝恢复。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr("video_agent.adapters.jianying.task.import_jianying_media", lambda files: None)
    monkeypatch.setattr("video_agent.adapters.jianying.task.assemble_jianying_timeline", lambda: None)
    _run(package)
    (package / "video-base.mp4").write_bytes(b"changed")

    with pytest.raises(JianyingTaskError, match="内容已变化"):
        _run(package)


def test_task_rejects_wrong_target_before_automation(tmp_path: Path, monkeypatch) -> None:
    """验证当前编辑器并非目标草稿时不会执行自动化步骤。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: pytest.fail("目标草稿不符时不应执行自动化"),
    )

    with pytest.raises(JianyingTaskError, match="当前编辑器不是目标草稿"):
        _run(package, project_verifier=lambda name: False)


def test_task_records_and_rejects_incompatible_environment(tmp_path: Path) -> None:
    """验证任务保存环境报告并拒绝在不兼容环境中运行。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    package = _create_package(tmp_path / "package", subtitle=False)

    with pytest.raises(JianyingTaskError, match="环境不兼容"):
        _run(package, environment_checker=lambda: {"compatible": False, "issues": ["缩放错误"]})

    state = get_jianying_task_state(package)
    assert state["environment"]["issues"] == ["缩放错误"]
    assert state["steps"] == {}


def test_task_rejects_live_concurrent_lock(tmp_path: Path) -> None:
    """验证同一导入包存在活跃任务锁时拒绝并发执行。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    (package / ".jianying-task.lock").write_text(str(os.getpid()), encoding="ascii")

    with pytest.raises(JianyingTaskError, match="已有任务正在执行"):
        _run(package)


def test_task_removes_stale_lock_and_continues(tmp_path: Path, monkeypatch) -> None:
    """验证已退出进程留下的任务锁不会阻塞恢复。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    lock = package / ".jianying-task.lock"
    lock.write_text("99999999", encoding="ascii")
    monkeypatch.setattr("video_agent.adapters.jianying.task.import_jianying_media", lambda files: None)
    monkeypatch.setattr("video_agent.adapters.jianying.task.assemble_jianying_timeline", lambda: None)

    _run(package)

    assert not lock.exists()


def test_task_requires_explicit_project_verifier(tmp_path: Path) -> None:
    """验证缺少目标草稿识别能力时任务默认拒绝执行。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    package = _create_package(tmp_path / "package", subtitle=False)

    with pytest.raises(JianyingTaskError, match="必须提供 project_verifier"):
        run_jianying_import_task(
            package,
            "目标草稿",
            environment_checker=lambda: {"compatible": True, "issues": []},
        )


def test_task_rejects_completion_when_draft_files_do_not_change(tmp_path: Path, monkeypatch) -> None:
    """验证关键草稿文件未变化时任务不能标记为完成。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr("video_agent.adapters.jianying.task.import_jianying_media", lambda files: None)
    monkeypatch.setattr("video_agent.adapters.jianying.task.assemble_jianying_timeline", lambda: None)

    with pytest.raises(JianyingTaskError, match="关键草稿文件未发生变化"):
        _run(package, draft_change_checker=lambda path, before: False)

    state = get_jianying_task_state(package)
    assert "completed_at" not in state
    assert state["draft_postcondition"]["status"] == "failed"
    assert state["draft_files_before"]


def test_task_resumes_postcondition_after_delayed_draft_save(tmp_path: Path, monkeypatch) -> None:
    """验证 UI 步骤已完成后可以恢复并确认延迟写入的草稿变化。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    calls: list[str] = []
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.import_jianying_media",
        lambda files: calls.append("import_media"),
    )
    monkeypatch.setattr(
        "video_agent.adapters.jianying.task.assemble_jianying_timeline",
        lambda: calls.append("assemble"),
    )
    with pytest.raises(JianyingTaskError, match="关键草稿文件未发生变化"):
        _run(package, draft_change_checker=lambda path, before: False)

    state = _run(package)

    assert calls == ["import_media", "assemble"]
    assert state["draft_postcondition"]["status"] == "completed"
    assert state["completed_at"]


def test_completed_task_does_not_require_draft_change_again(tmp_path: Path, monkeypatch) -> None:
    """验证已成功完成的恢复任务不会再次强制要求草稿文件变化。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    package = _create_package(tmp_path / "package", subtitle=False)
    monkeypatch.setattr("video_agent.adapters.jianying.task.import_jianying_media", lambda files: None)
    monkeypatch.setattr("video_agent.adapters.jianying.task.assemble_jianying_timeline", lambda: None)
    completed = _run(package)

    resumed = _run(
        package,
        draft_state_reader=lambda path: pytest.fail("已完成任务不应重新记录草稿状态"),
        draft_change_checker=lambda path, before: pytest.fail("已完成任务不应重新检查草稿变化"),
    )

    assert resumed["completed_at"] == completed["completed_at"]


def test_default_draft_state_reader_observes_metadata_only(tmp_path: Path) -> None:
    """验证默认草稿状态采集器仅记录关键文件元数据。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    from video_agent.adapters.jianying.task import _draft_file_state

    project = tmp_path / "project"
    timeline = project / "timeline"
    timeline.mkdir(parents=True)
    encrypted = project / "draft_content.json"
    encrypted.write_bytes(b"encrypted")
    (timeline / "draft_meta_info.json").write_bytes(b"meta")
    (project / "unrelated.bin").write_bytes(b"ignored")

    state = _draft_file_state(project)

    assert set(state) == {"draft_content.json", "timeline/draft_meta_info.json"}
    assert state["draft_content.json"]["size"] == len(b"encrypted")


def test_default_draft_path_rejects_path_traversal() -> None:
    """验证默认草稿路径解析器拒绝包含路径的草稿名称。"""
    from video_agent.adapters.jianying.task import _draft_project_path

    with pytest.raises(JianyingTaskError, match="不能"):
        _draft_project_path("../其他草稿")
