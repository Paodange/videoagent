from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from video_agent.adapters.jianying.direct_draft import DirectDraftError, DirectDraftWriter
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def _make_timeline(tmp_path: Path) -> Timeline:
    """创建有效的单轨测试时间线。"""
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    return Timeline(
        id="test-tl",
        canvas=Canvas(width=1920, height=1080, fps=30),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(
                        id="c1",
                        source=source,
                        timeline_start_ms=0,
                        duration_ms=2000,
                    )
                ],
            )
        ],
    )


def _make_mock_draft_lib():
    """构建最小 pyJianYingDraft 模拟库。"""
    lib = MagicMock()
    script_instance = MagicMock()
    lib.Script_file.return_value = script_instance
    return lib


def test_write_creates_draft_directory(tmp_path):
    """正常时间线应在草稿根目录下创建以草稿名命名的目录。"""
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    timeline = _make_timeline(tmp_path)
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        result = writer.write(timeline, "我的草稿")

    assert result == draft_root / "我的草稿"
    assert result.is_dir()
    mock_lib.Script_file.assert_called_once()


def test_write_raises_when_draft_exists(tmp_path):
    """草稿目录已存在时抛出 DirectDraftError。"""
    draft_root = tmp_path / "drafts"
    existing = draft_root / "已有草稿"
    existing.mkdir(parents=True)
    timeline = _make_timeline(tmp_path)
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="已存在"):
            writer.write(timeline, "已有草稿")


def test_write_raises_when_lib_not_installed(tmp_path):
    """pyJianYingDraft 未安装时抛出含安装指引的 DirectDraftError。"""
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    timeline = _make_timeline(tmp_path)

    with patch(
        "video_agent.adapters.jianying.direct_draft._import_draft_lib",
        side_effect=DirectDraftError(
            "pyJianYingDraft 未安装，无法写入旧版剪映草稿。"
            " 请运行: uv pip install 'video-agent[jianying-legacy]'"
        ),
    ):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="jianying-legacy"):
            writer.write(timeline, "我的草稿")


def test_write_raises_on_multi_video_track(tmp_path):
    """多视频轨时间线应抛出 DirectDraftError。"""
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    timeline = Timeline(
        id="multi-track",
        canvas=Canvas(width=1920, height=1080, fps=30),
        tracks=[
            Track(
                id="video-1",
                type=TrackType.VIDEO,
                clips=[Clip(id="c1", source=source, timeline_start_ms=0, duration_ms=1000)],
            ),
            Track(
                id="video-2",
                type=TrackType.VIDEO,
                clips=[Clip(id="c2", source=source, timeline_start_ms=0, duration_ms=1000)],
            ),
        ],
    )
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="单条视频轨"):
            writer.write(timeline, "我的草稿")


def test_write_raises_on_video_gap(tmp_path):
    """视频片段有空隙时抛出 DirectDraftError。"""
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    timeline = Timeline(
        id="gap-timeline",
        canvas=Canvas(width=1920, height=1080, fps=30),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(id="c1", source=source, timeline_start_ms=0, duration_ms=1000),
                    Clip(id="c2", source=source, timeline_start_ms=2000, duration_ms=1000),
                ],
            )
        ],
    )
    draft_root = tmp_path / "drafts"
    draft_root.mkdir()
    mock_lib = _make_mock_draft_lib()

    with patch("video_agent.adapters.jianying.direct_draft._import_draft_lib", return_value=mock_lib):
        writer = DirectDraftWriter(draft_root=draft_root)
        with pytest.raises(DirectDraftError, match="空隙"):
            writer.write(timeline, "我的草稿")
