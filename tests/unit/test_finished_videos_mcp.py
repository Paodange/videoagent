from __future__ import annotations

from pathlib import Path
from time import monotonic, sleep

import pytest

from video_agent.analysis import AnalysisCapabilityState, CapabilityStatus, SegmentKind
from video_agent.mcp import server
from video_agent.media.probe import MediaInfo, MediaStream


def _wait(task_id: str) -> dict:
    """等待历史成片分析任务结束。

    参数:
        task_id: 待等待任务 ID。

    返回:
        最终任务记录。

    异常:
        AssertionError: 五秒内任务未结束时抛出。
    """
    deadline = monotonic() + 5
    while monotonic() < deadline:
        task = server.task_get_status(task_id)
        if task["status"] in {"completed", "failed"}:
            return task
        sleep(0.01)
    raise AssertionError("历史成片分析任务未在期限内结束")


def _probe(path: Path) -> MediaInfo:
    """构造历史成片测试使用的媒体探测结果。

    参数:
        path: 被探测的测试视频路径。

    返回:
        固定六秒横屏视频信息。
    """
    stat = path.stat()
    return MediaInfo(
        path=path,
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        duration_ms=6000,
        format_name="mp4",
        streams=[MediaStream(index=0, type="video", width=1920, height=1080)],
    )


def _detect(path: Path, duration_ms: int):
    """构造可用的确定性镜头检测结果。

    参数:
        path: 被分析的视频路径。
        duration_ms: 视频总时长，单位为毫秒。

    返回:
        三个可信镜头、可用能力状态和空限制列表。
    """
    assert duration_ms == 6000
    return (
        [
            (0, 1000, SegmentKind.SHOT),
            (1000, 3000, SegmentKind.SHOT),
            (3000, 6000, SegmentKind.SHOT),
        ],
        AnalysisCapabilityState(
            capability="shot_detection", status=CapabilityStatus.AVAILABLE
        ),
        [],
    )


def _unavailable(path: Path, duration_ms: int):
    """构造不可用且仅回退整视频的镜头检测结果。

    参数:
        path: 被分析的视频路径。
        duration_ms: 视频总时长，单位为毫秒。

    返回:
        整视频基础片段、不可用能力状态和诚实限制。
    """
    detail = "未安装 PySceneDetect，整段视频不代表真实镜头节奏"
    return (
        [(0, duration_ms, SegmentKind.WHOLE_VIDEO)],
        AnalysisCapabilityState(
            capability="shot_detection", status=CapabilityStatus.UNAVAILABLE, detail=detail
        ),
        [detail],
    )


def _create_dirs(tmp_path: Path) -> tuple[Path, Path]:
    """创建测试项目所需的素材和历史成片目录。

    参数:
        tmp_path: pytest 提供的临时目录。

    返回:
        素材目录与历史成片目录。
    """
    materials, finished = tmp_path / "materials", tmp_path / "finished"
    materials.mkdir()
    finished.mkdir()
    return materials, finished


def test_project_create_is_backward_compatible_and_detects_finished_authorization_tampering(
    tmp_path: Path, monkeypatch
) -> None:
    """验证旧创建调用兼容，且历史成片授权篡改会被拒绝。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials, finished = _create_dirs(tmp_path)
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    legacy_call = server.project_create("旧调用", str(materials), str(tmp_path / "output"))
    assert legacy_call["finished_videos_dir"] is None
    assert legacy_call["allow_remote_visual_analysis"] is False

    project = server.project_create(
        "成片项目", str(materials), str(tmp_path / "output-2"), str(finished), True
    )
    project["finished_videos_dir"] = None
    server._write("projects", project)
    with pytest.raises(ValueError, match="授权信息已被篡改"):
        server.project_analyze_finished_videos(project["id"], "vlog")


def test_project_update_only_changes_explicit_finished_video_settings(
    tmp_path: Path, monkeypatch
) -> None:
    """验证项目更新仅显式设置或清除历史成片相关授权。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials, finished = _create_dirs(tmp_path)
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    project = server.project_create("项目", str(materials), str(tmp_path / "output"))

    updated = server.project_update(project["id"], finished_videos_dir=str(finished))
    remote = server.project_update(project["id"], allow_remote_visual_analysis=True)
    cleared = server.project_update(project["id"], clear_finished_videos_dir=True)

    assert updated["finished_videos_dir"] == str(finished.resolve())
    assert remote["finished_videos_dir"] == str(finished.resolve())
    assert remote["allow_remote_visual_analysis"] is True
    assert cleared["finished_videos_dir"] is None
    assert server._read("project_authorizations", project["id"])["finished_videos_dir"] is None
    with pytest.raises(ValueError, match="不存在"):
        server.project_update(project["id"], finished_videos_dir=str(tmp_path / "missing"))
    with pytest.raises(TypeError):
        server.project_update(project["id"], name="越权更新")


def test_finished_video_analysis_persists_deterministic_metrics_and_report(
    tmp_path: Path, monkeypatch
) -> None:
    """验证历史成片分析持久化稳定 ID、节奏指标与报告。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials, finished = _create_dirs(tmp_path)
    nested = finished / "nested"
    nested.mkdir()
    video = nested / "one.mp4"
    video.write_bytes(b"unchanged")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _probe)
    monkeypatch.setattr(server, "detect_video_segments", _detect)
    project = server.project_create(
        "项目", str(materials), str(tmp_path / "output"), str(finished)
    )

    before = video.read_bytes()
    task = _wait(server.project_analyze_finished_videos(project["id"], "vlog")["id"])
    report = server.project_get_finished_video_report(project["id"])
    metric = report["metrics"][0]

    assert task["status"] == "completed"
    assert report["analyzed"] == 1
    assert metric["aspect_ratio"] == "16:9"
    assert metric["duration_ms"] == 6000
    assert metric["median_shot_duration_ms"] == 2000
    assert metric["shot_duration_iqr_ms"] == 1000
    assert metric["opening_3s_cut_count"] == 1
    stored = server._read("finished_video_metrics", metric["video_id"])
    assert stored["project_id"] == project["id"]
    assert all(stored[key] == value for key, value in metric.items())
    assert video.read_bytes() == before


def test_finished_video_analysis_requires_directory_and_is_honest_when_detection_unavailable(
    tmp_path: Path, monkeypatch
) -> None:
    """验证无目录时拒绝分析，镜头能力不可用时不生成伪节奏指标。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials, finished = _create_dirs(tmp_path)
    (finished / "one.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _probe)
    monkeypatch.setattr(server, "detect_video_segments", _unavailable)
    no_dir = server.project_create("无目录", str(materials), str(tmp_path / "output"))
    with pytest.raises(ValueError, match="未授权"):
        server.project_analyze_finished_videos(no_dir["id"], "vlog")

    project = server.project_create(
        "项目", str(materials), str(tmp_path / "output-2"), str(finished)
    )
    completed = _wait(server.project_analyze_finished_videos(project["id"], "vlog")["id"])
    report = server.project_get_finished_video_report(project["id"])
    assert completed["status"] == "completed"
    assert report["metrics"] == []
    assert report["failed"] == 1
    assert any("不代表真实镜头节奏" in item for item in report["limitations"])


def test_finished_video_reports_and_ids_are_isolated_between_projects(
    tmp_path: Path, monkeypatch
) -> None:
    """验证相同相对路径在不同项目产生不同 ID，且报告归属不可串改。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials, finished = _create_dirs(tmp_path)
    (finished / "one.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _probe)
    monkeypatch.setattr(server, "detect_video_segments", _detect)
    first = server.project_create("一", str(materials), str(tmp_path / "one"), str(finished))
    second = server.project_create("二", str(materials), str(tmp_path / "two"), str(finished))
    _wait(server.project_analyze_finished_videos(first["id"], "vlog")["id"])
    _wait(server.project_analyze_finished_videos(second["id"], "vlog")["id"])
    first_report = server.project_get_finished_video_report(first["id"])
    second_report = server.project_get_finished_video_report(second["id"])
    assert first_report["metrics"][0]["video_id"] != second_report["metrics"][0]["video_id"]

    first_report["project_id"] = second["id"]
    server._write("finished_video_reports", first_report)
    with pytest.raises(ValueError, match="归属已被篡改"):
        server.project_get_finished_video_report(first["id"])
