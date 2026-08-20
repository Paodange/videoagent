from __future__ import annotations

import os
from pathlib import Path
from time import monotonic, sleep

import pytest

from video_agent.analysis import (
    AnalysisCapabilityState,
    CapabilityStatus,
    SegmentKind,
)
from video_agent.analysis.interfaces import TranscriptSpan, VisualObservation
from video_agent.mcp import server
from video_agent.media.probe import MediaInfo, MediaStream


@pytest.fixture(autouse=True)
def _clear_optional_analysis_env(monkeypatch) -> None:
    """清理可选分析能力环境变量，避免单元测试访问真实模型。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    for name in (
        "VIDEO_AGENT_WHISPER_MODEL",
        "VIDEO_AGENT_VISION_BASE_URL",
        "VIDEO_AGENT_VISION_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def _fake_probe(path: Path) -> MediaInfo:
    """构造基础分析测试使用的视频探测结果。

    参数:
        path: 被探测的测试媒体路径。

    返回:
        固定两秒视频媒体信息。
    """
    stat = path.stat()
    return MediaInfo(
        path=path,
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        duration_ms=2000,
        format_name="mp4",
        streams=[MediaStream(index=0, type="video", width=320, height=240)],
    )


def _fake_detect(path: Path, duration_ms: int):
    """模拟不可用的镜头检测能力。

    参数:
        path: 被分析的视频路径。
        duration_ms: 视频时长，单位为毫秒。

    返回:
        整段视频片段、不可用能力状态和限制。
    """
    detail = "测试环境未提供镜头检测，整段视频不代表镜头切分"
    return (
        [(0, duration_ms, SegmentKind.WHOLE_VIDEO)],
        AnalysisCapabilityState(
            capability="shot_detection",
            status=CapabilityStatus.UNAVAILABLE,
            detail=detail,
        ),
        [detail],
    )


def _fake_extract(source: Path, at_ms: int, output: Path) -> Path:
    """模拟任意时间点抽取关键帧成功。

    参数:
        source: 被分析的视频路径。
        at_ms: 抽帧时间点，单位为毫秒。
        output: 关键帧输出路径。

    返回:
        已创建的关键帧输出路径。
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"jpg")
    return output


def _wait(task_id: str) -> dict:
    """等待分析测试任务结束。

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
    raise AssertionError("分析任务未在期限内结束")


def test_scan_adds_stable_material_identity(tmp_path: Path, monkeypatch) -> None:
    """验证素材扫描增加稳定 ID、相对路径和修改时间。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    nested = materials / "nested"
    nested.mkdir(parents=True)
    video = nested / "video.mp4"
    video.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )

    _wait(server.project_scan_materials(project["id"])["id"])
    first = server._read("materials", project["id"])["materials"][0]
    _wait(server.project_scan_materials(project["id"])["id"])
    second = server._read("materials", project["id"])["materials"][0]

    assert first["id"] == second["id"]
    assert first["relative_path"] == "nested/video.mp4"
    assert first["mtime_ns"] == video.stat().st_mtime_ns
    assert first["hash_algorithm"] == "sha256"
    assert len(first["content_sha256"]) == 64


def test_material_analysis_status_reports_pending_cached_and_completed(
    tmp_path: Path, monkeypatch
) -> None:
    """验证逐素材状态接口区分待分析、跨项目缓存和项目内完成状态。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    first_materials = tmp_path / "materials-a"
    second_materials = tmp_path / "materials-b"
    first_materials.mkdir()
    second_materials.mkdir()
    (first_materials / "first.mp4").write_bytes(b"shared-video")
    (second_materials / "second.mp4").write_bytes(b"shared-video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    first = server.project_create(
        "状态项目一", str(first_materials), str(tmp_path / "output-a")
    )
    second = server.project_create(
        "状态项目二", str(second_materials), str(tmp_path / "output-b")
    )
    _wait(server.project_scan_materials(first["id"])["id"])
    _wait(server.project_scan_materials(second["id"])["id"])

    pending = server.project_get_material_analysis_status(first["id"])
    _wait(server.project_analyze_materials(first["id"], enable_vision=False)["id"])
    completed = server.project_get_material_analysis_status(first["id"])
    cached = server.project_get_material_analysis_status(second["id"])

    assert pending["summary"]["needs_analysis"] == 1
    assert completed["summary"]["completed"] == 1
    assert completed["materials"][0]["status"] == "completed"
    assert cached["summary"]["cached"] == 1
    assert cached["materials"][0]["cache_hit"] is True


def test_same_content_reuses_analysis_across_projects(
    tmp_path: Path, monkeypatch
) -> None:
    """验证同一文件内容在不同项目和路径下复用完整分析。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    calls: list[Path] = []

    def tracking_detect(path: Path, duration_ms: int):
        """记录实际镜头分析调用并返回固定结果。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            固定的整段视频分析结果。
        """
        calls.append(path)
        return _fake_detect(path, duration_ms)

    first_materials = tmp_path / "materials-a"
    second_materials = tmp_path / "materials-b"
    first_materials.mkdir()
    second_materials.mkdir()
    (first_materials / "original.mp4").write_bytes(b"same-content")
    (second_materials / "renamed.mp4").write_bytes(b"same-content")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", tracking_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    first = server.project_create(
        "项目一", str(first_materials), str(tmp_path / "output-a")
    )
    second = server.project_create(
        "项目二", str(second_materials), str(tmp_path / "output-b")
    )

    _wait(server.project_scan_materials(first["id"])["id"])
    _wait(server.project_scan_materials(second["id"])["id"])
    first_result = _wait(server.project_analyze_materials(first["id"])["id"])
    second_result = _wait(server.project_analyze_materials(second["id"])["id"])
    second_analysis = next(
        item
        for item in server._list_records("material_analyses")
        if item["project_id"] == second["id"]
    )
    second_segment = server._read(
        "material_segments", second_analysis["segment_ids"][0]
    )

    assert first_result["result"]["analyzed"] == 1
    assert second_result["result"]["reused"] == 1
    assert len(calls) == 1
    assert second_analysis["cache_hit"] is True
    assert Path(second_segment["keyframe_path"]).is_relative_to(
        tmp_path / "output-b" / "analysis"
    )


def test_content_change_with_same_size_and_mtime_invalidates_analysis(
    tmp_path: Path, monkeypatch
) -> None:
    """验证文件大小和时间未变但内容变化时不会错误跳过分析。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    calls: list[Path] = []

    def tracking_detect(path: Path, duration_ms: int):
        """记录实际镜头分析调用并返回固定结果。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            固定的整段视频分析结果。
        """
        calls.append(path)
        return _fake_detect(path, duration_ms)

    materials = tmp_path / "materials"
    materials.mkdir()
    video = materials / "video.mp4"
    video.write_bytes(b"content-a")
    original_mtime = video.stat().st_mtime_ns
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", tracking_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "内容变化项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])

    video.write_bytes(b"content-b")
    os.utime(video, ns=(original_mtime, original_mtime))
    _wait(server.project_scan_materials(project["id"])["id"])
    rebuilt = _wait(server.project_analyze_materials(project["id"])["id"])

    assert rebuilt["result"]["analyzed"] == 1
    assert rebuilt["result"]["skipped"] == 0
    assert rebuilt["result"]["reused"] == 0
    assert len(calls) == 2


def test_analysis_configuration_change_and_force_bypass_cache(
    tmp_path: Path, monkeypatch
) -> None:
    """验证模型配置变化和强制分析均绕过已有内容缓存。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    calls: list[Path] = []

    def tracking_detect(path: Path, duration_ms: int):
        """记录实际镜头分析调用并返回固定结果。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            固定的整段视频分析结果。
        """
        calls.append(path)
        return _fake_detect(path, duration_ms)

    def unavailable_transcriber():
        """模拟配置存在但当前无法创建转录器。

        返回:
            始终返回空值，表示能力不可用。
        """
        return None

    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", tracking_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "配置变化项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])

    monkeypatch.setenv("VIDEO_AGENT_WHISPER_MODEL", "small")
    monkeypatch.setattr(server, "_create_transcriber", unavailable_transcriber)
    changed = _wait(server.project_analyze_materials(project["id"])["id"])
    forced = _wait(server.project_analyze_materials(project["id"], force=True)["id"])

    assert changed["result"]["analyzed"] == 1
    assert changed["result"]["reused"] == 0
    assert forced["result"]["analyzed"] == 1
    assert len(calls) == 3


def test_analyze_persists_segments_skips_unchanged_and_force_rebuilds(
    tmp_path: Path, monkeypatch
) -> None:
    """验证基础分析持久化片段，并支持增量跳过和强制重建。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])

    first = _wait(server.project_analyze_materials(project["id"])["id"])
    skipped = _wait(server.project_analyze_materials(project["id"])["id"])
    forced = _wait(server.project_analyze_materials(project["id"], force=True)["id"])
    report = server.project_get_analysis_report(project["id"])
    analysis = server._list_records("material_analyses")[0]
    segment = server._read("material_segments", analysis["segment_ids"][0])

    assert first["result"]["analyzed"] == 1
    assert skipped["result"]["skipped"] == 1
    assert forced["result"]["analyzed"] == 1
    assert report == forced["result"]
    assert segment["kind"] == "whole_video"
    assert Path(segment["keyframe_path"]).is_relative_to(
        tmp_path / "output" / "analysis"
    )
    assert analysis["capabilities"][0]["status"] == "unavailable"
    capability = {
        item["capability"]: item["status"] for item in analysis["capabilities"]
    }
    assert capability["transcription"] == "unavailable"
    assert capability["visual_analysis"] == "unavailable"
    assert capability["retrieval"] == "available"
    retrieval = next(
        item for item in analysis["capabilities"] if item["capability"] == "retrieval"
    )
    assert retrieval["detail"] == "已支持本地确定性关键词检索"
    assert "尚无向量或模型语义片段检索" in report["limitations"]


def test_analyze_isolates_single_material_failure(tmp_path: Path, monkeypatch) -> None:
    """验证单素材分析失败不会影响其他素材并进入报告。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "good.mp4").write_bytes(b"video")
    (materials / "bad.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)

    def selective_detect(path: Path, duration_ms: int):
        """仅让指定测试素材的镜头检测失败。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            正常素材的整段视频分析结果。

        异常:
            RuntimeError: 文件名为 bad.mp4 时抛出。
        """
        if path.name == "bad.mp4":
            raise RuntimeError("镜头检测损坏")
        return _fake_detect(path, duration_ms)

    monkeypatch.setattr(server, "detect_video_segments", selective_detect)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])

    completed = _wait(server.project_analyze_materials(project["id"])["id"])

    assert completed["status"] == "completed"
    assert completed["result"]["analyzed"] == 1
    assert completed["result"]["failed"] == 1
    assert "镜头检测损坏" in completed["result"]["failures"][0]["error"]


def test_rebuild_removes_old_segments_and_keyframes_after_boundary_change(
    tmp_path: Path, monkeypatch
) -> None:
    """验证片段边界变化后删除旧片段记录和关键帧。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])
    old_segment = server._list_records("material_segments")[0]
    old_keyframe = Path(old_segment["keyframe_path"])
    orphan = old_keyframe.parent / "orphan.jpg"
    orphan.write_bytes(b"stale")

    def changed_detect(path: Path, duration_ms: int):
        """返回变化后的两个片段边界。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            两个整段类型的测试片段和能力状态。
        """
        _, capability, limitations = _fake_detect(path, duration_ms)
        return (
            [(0, 800, SegmentKind.WHOLE_VIDEO), (800, 2000, SegmentKind.WHOLE_VIDEO)],
            capability,
            limitations,
        )

    def flexible_extract(source: Path, at_ms: int, output: Path) -> Path:
        """模拟任意片段中点抽帧成功。

        参数:
            source: 被分析的视频路径。
            at_ms: 抽帧时间点，单位为毫秒。
            output: 关键帧输出路径。

        返回:
            已创建的关键帧路径。
        """
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(str(at_ms).encode())
        return output

    monkeypatch.setattr(server, "detect_video_segments", changed_detect)
    monkeypatch.setattr(server, "extract_keyframe", flexible_extract)
    _wait(server.project_analyze_materials(project["id"], force=True)["id"])

    assert len(server._list_records("material_segments")) == 2
    assert old_segment["id"] not in {
        item["id"] for item in server._list_records("material_segments")
    }
    assert not old_keyframe.exists()
    assert not orphan.exists()


def test_failed_and_partial_unchanged_analyses_are_retried(
    tmp_path: Path, monkeypatch
) -> None:
    """验证未变化的 FAILED 和 PARTIAL 分析都会自动重试。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    attempts = 0

    def retry_detect(path: Path, duration_ms: int):
        """首次失败，后续返回基础片段。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            第二次及后续调用的基础片段结果。

        异常:
            RuntimeError: 首次调用时抛出。
        """
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("首次失败")
        return _fake_detect(path, duration_ms)

    monkeypatch.setattr(server, "detect_video_segments", retry_detect)
    monkeypatch.setattr(
        server,
        "extract_keyframe",
        lambda source, at_ms, output: (_ for _ in ()).throw(RuntimeError("抽帧失败")),
    )
    failed = _wait(server.project_analyze_materials(project["id"])["id"])
    partial = _wait(server.project_analyze_materials(project["id"])["id"])
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    completed = _wait(server.project_analyze_materials(project["id"])["id"])

    assert failed["result"]["failed"] == 1
    assert partial["result"]["failed"] == 0
    assert partial["result"]["failures"]
    assert completed["result"]["analyzed"] == 1
    assert completed["result"]["skipped"] == 0
    assert server._list_records("material_analyses")[0]["status"] == "completed"


def test_failed_rebuild_removes_previous_segments_and_keyframes(
    tmp_path: Path, monkeypatch
) -> None:
    """验证重建失败后旧片段记录和关键帧不会继续残留。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])
    old_keyframe = Path(server._list_records("material_segments")[0]["keyframe_path"])

    def broken_detect(path: Path, duration_ms: int):
        """模拟重建阶段镜头检测失败。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            此函数始终抛出异常，不会返回。

        异常:
            RuntimeError: 每次调用均抛出。
        """
        raise RuntimeError("重建失败")

    monkeypatch.setattr(server, "detect_video_segments", broken_detect)
    rebuilt = _wait(server.project_analyze_materials(project["id"], force=True)["id"])

    assert rebuilt["result"]["failed"] == 1
    assert server._list_records("material_segments") == []
    assert server._list_records("material_analyses")[0]["status"] == "failed"
    assert not old_keyframe.exists()


def test_analyze_cleans_removed_material_records_and_keyframes(
    tmp_path: Path, monkeypatch
) -> None:
    """验证重扫移除视频后分析任务清理其记录和关键帧。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    video = materials / "video.mp4"
    video.write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])
    keyframe = Path(server._list_records("material_segments")[0]["keyframe_path"])
    video.unlink()
    _wait(server.project_scan_materials(project["id"])["id"])

    report = _wait(server.project_analyze_materials(project["id"])["id"])["result"]

    assert report["total"] == 0
    assert server._list_records("material_analyses") == []
    assert server._list_records("material_segments") == []
    assert not keyframe.exists()


def test_cleanup_rejects_keyframe_outside_authorized_analysis_dir(
    tmp_path: Path, monkeypatch
) -> None:
    """验证清理拒绝删除授权分析目录外的关键帧。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"keep")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])
    segment = server._list_records("material_segments")[0]
    segment["keyframe_path"] = str(outside)
    server._write("material_segments", segment)

    task = _wait(server.project_analyze_materials(project["id"], force=True)["id"])

    assert task["status"] == "failed"
    assert outside.read_bytes() == b"keep"


def test_analyze_integrates_transcription_and_isolates_visual_segment_failure(
    tmp_path: Path, monkeypatch
) -> None:
    """验证素材只转录一次，并隔离单片段视觉失败。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)

    def two_segments(path: Path, duration_ms: int):
        """构造两个测试片段。

        参数:
            path: 被分析的视频路径。
            duration_ms: 视频时长，单位为毫秒。

        返回:
            两个片段及基础镜头检测状态。
        """
        _, capability, limits = _fake_detect(path, duration_ms)
        return (
            [(0, 1000, SegmentKind.SHOT), (1000, 2000, SegmentKind.SHOT)],
            capability,
            limits,
        )

    def extract(source: Path, at_ms: int, output: Path) -> Path:
        """模拟抽取任意关键帧。

        参数:
            source: 被分析的视频路径。
            at_ms: 抽帧时间点，单位为毫秒。
            output: 关键帧输出路径。

        返回:
            已创建的关键帧路径。
        """
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(str(at_ms).encode())
        return output

    class FakeTranscriber:
        """记录调用次数的假转录器。"""

        calls = 0

        def transcribe(self, media_path: Path) -> list[TranscriptSpan]:
            """返回跨片段的假转录结果。

            参数:
                media_path: 待转录媒体路径。

            返回:
                三个带时间边界的假转录片段。
            """
            self.calls += 1
            return [
                TranscriptSpan(start_ms=100, end_ms=500, text="第一句"),
                TranscriptSpan(start_ms=900, end_ms=1100, text="跨界"),
                TranscriptSpan(start_ms=1500, end_ms=1900, text="第二句"),
            ]

    class FakeVisualAnalyzer:
        """第二次调用失败的假视觉分析器。"""

        calls = 0

        def analyze_keyframe(
            self, keyframe: bytes | str | list[bytes], media_type: str = "image/jpeg"
        ) -> VisualObservation:
            """返回首帧观察并让第二帧失败。

            参数:
                keyframe: 待分析的关键帧数据。
                media_type: 关键帧 MIME 类型。

            返回:
                首次调用的假视觉观察。

            异常:
                RuntimeError: 第二次调用时抛出。
            """
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("单帧失败")
            return VisualObservation.model_validate(
                {
                    "summary": "室内人物",
                    "tags": [
                        {"name": "人物", "source": "fake-vision", "confidence": 0.8}
                    ],
                    "confidence": 0.9,
                }
            )

    transcriber = FakeTranscriber()
    visual_analyzer = FakeVisualAnalyzer()
    monkeypatch.setattr(server, "detect_video_segments", two_segments)
    monkeypatch.setattr(server, "extract_keyframe", extract)
    monkeypatch.setattr(server, "_create_transcriber", lambda: transcriber)
    monkeypatch.setattr(server, "_create_visual_analyzer", lambda: visual_analyzer)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])

    report = _wait(server.project_analyze_materials(project["id"])["id"])["result"]
    analysis = server._list_records("material_analyses")[0]
    segments = sorted(
        server._list_records("material_segments"), key=lambda item: item["index"]
    )
    transcript_record = server._list_records("material_transcripts")[0]
    capability = {
        item["capability"]: item["status"] for item in analysis["capabilities"]
    }

    assert transcriber.calls == 1
    assert transcript_record["spans"] == [
        {"start_ms": 100, "end_ms": 500, "text": "第一句", "confidence": None},
        {"start_ms": 900, "end_ms": 1100, "text": "跨界", "confidence": None},
        {"start_ms": 1500, "end_ms": 1900, "text": "第二句", "confidence": None},
    ]
    assert visual_analyzer.calls == 2
    assert segments[0]["transcript"] == "第一句 跨界"
    assert segments[1]["transcript"] == "跨界 第二句"
    assert segments[0]["visual_summary"] == "室内人物"
    assert segments[0]["labels"][0] == {
        "name": "人物",
        "source": "fake-vision",
        "confidence": 0.8,
    }
    assert segments[1]["visual_summary"] is None
    assert capability["transcription"] == "available"
    assert capability["visual_analysis"] == "failed"
    assert analysis["status"] == "partial"
    assert report["failed"] == 0
    assert report["failures"]


def test_transcription_failure_keeps_base_segments(tmp_path: Path, monkeypatch) -> None:
    """验证转录失败不会丢失基础片段。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)

    class FailedTranscriber:
        """始终失败的假转录器。"""

        def transcribe(self, media_path: Path) -> list[TranscriptSpan]:
            """模拟素材转录失败。

            参数:
                media_path: 待转录媒体路径。

            返回:
                此方法不会返回结果。

            异常:
                RuntimeError: 始终抛出。
            """
            raise RuntimeError("模型失败")

    monkeypatch.setattr(server, "_create_transcriber", FailedTranscriber)
    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])

    _wait(server.project_analyze_materials(project["id"], enable_vision=False)["id"])
    analysis = server._list_records("material_analyses")[0]
    segment = server._list_records("material_segments")[0]
    capability = {
        item["capability"]: item["status"] for item in analysis["capabilities"]
    }

    assert segment["transcript"] is None
    assert analysis["status"] == "partial"
    assert capability["transcription"] == "failed"

    class EmptyTranscriber:
        """成功返回空结果的假转录器。"""

        def transcribe(self, media_path: Path) -> list[TranscriptSpan]:
            """模拟成功但没有语音文本的转录。

            参数:
                media_path: 待转录媒体路径。

            返回:
                空转录片段列表。
            """
            return []

    monkeypatch.setattr(server, "_create_transcriber", EmptyTranscriber)
    _wait(
        server.project_analyze_materials(
            project["id"], force=True, enable_vision=False
        )["id"]
    )
    analysis = server._list_records("material_analyses")[0]
    segment = server._list_records("material_segments")[0]
    capability = {
        item["capability"]: item["status"] for item in analysis["capabilities"]
    }

    assert segment["transcript"] is None
    assert analysis["status"] == "completed"
    assert capability["transcription"] == "available"


def test_analyze_visual_structured_labels_written_to_segment(
    tmp_path: Path, monkeypatch
) -> None:
    """验证视觉分析结构化字段以 vision_structured 来源写入片段 labels。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    import json as _json

    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "video.mp4").write_bytes(b"video")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VIDEO_AGENT_VISION_BASE_URL", "https://vision.invalid/v1")
    monkeypatch.setenv("VIDEO_AGENT_VISION_MODEL", "vision-model")
    monkeypatch.setattr(server, "probe_media", _fake_probe)
    monkeypatch.setattr(server, "detect_video_segments", _fake_detect)
    monkeypatch.setattr(server, "extract_keyframe", _fake_extract)

    visual_json = _json.dumps(
        {
            "summary": "人物在室内对镜头微笑",
            "tags": [],
            "confidence": 0.9,
            "shot_size": "medium",
            "emotion": "happy",
            "color_mood": "warm",
            "camera_movement": None,
            "scene_type": "indoor",
        }
    )
    api_body = _json.dumps(
        {"choices": [{"message": {"content": visual_json}}]}
    ).encode()

    class _FakeResp:
        """模拟 urlopen 返回的上下文管理响应。"""

        def __enter__(self):
            """进入响应上下文。

            返回:
                当前假响应。
            """
            return self

        def __exit__(self, *args):
            """退出响应上下文。

            参数:
                args: 上下文管理器传入的异常信息。
            """

        def read(self) -> bytes:
            """读取假响应内容。

            返回:
                编码后的 OpenAI-compatible 响应。
            """
            return api_body

    monkeypatch.setattr(
        "video_agent.adapters.models.vision.urlopen",
        lambda req, timeout: _FakeResp(),
    )

    project = server.project_create(
        "分析项目", str(materials), str(tmp_path / "output")
    )
    _wait(server.project_scan_materials(project["id"])["id"])
    _wait(server.project_analyze_materials(project["id"])["id"])

    segment = server._list_records("material_segments")[0]
    label_names = {item["name"] for item in segment["labels"]}
    label_sources = {item["source"] for item in segment["labels"]}

    assert "shot_size:medium" in label_names
    assert "emotion:happy" in label_names
    assert "color_mood:warm" in label_names
    assert "scene_type:indoor" in label_names
    assert not any("camera_movement" in n for n in label_names)
    assert "vision_structured" in label_sources
