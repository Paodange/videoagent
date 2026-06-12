import pytest
from pydantic import ValidationError

from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def test_timeline_duration() -> None:
    """验证时间线总时长取最晚结束片段。"""
    timeline = Timeline(
        id="edit-001",
        canvas=Canvas(width=1080, height=1920, fps=30),
        tracks=[
            Track(
                id="video-main",
                type=TrackType.VIDEO,
                clips=[
                    Clip(
                        id="clip-001",
                        source="D:/materials/a.mp4",
                        timeline_start_ms=0,
                        duration_ms=4200,
                    ),
                    Clip(
                        id="clip-002",
                        source="D:/materials/b.mp4",
                        timeline_start_ms=4200,
                        duration_ms=1800,
                    ),
                ],
            )
        ],
    )

    assert timeline.duration_ms == 6000


def test_track_rejects_overlapping_clips() -> None:
    """验证单条轨道拒绝重叠片段。"""
    with pytest.raises(ValidationError, match="overlapping clips"):
        Track(
            id="video-main",
            type=TrackType.VIDEO,
            clips=[
                Clip(
                    id="clip-001",
                    source="D:/materials/a.mp4",
                    timeline_start_ms=0,
                    duration_ms=4200,
                ),
                Clip(
                    id="clip-002",
                    source="D:/materials/b.mp4",
                    timeline_start_ms=4000,
                    duration_ms=1800,
                ),
            ],
        )


def test_timeline_rejects_duplicate_clip_ids_across_tracks() -> None:
    """验证时间线拒绝跨轨道重复片段 ID。"""
    clip = Clip(
        id="clip-001",
        source="D:/materials/a.mp4",
        timeline_start_ms=0,
        duration_ms=1000,
    )
    with pytest.raises(ValidationError, match="duplicate clip ids"):
        Timeline(
            id="edit-001",
            canvas=Canvas(width=1080, height=1920, fps=30),
            tracks=[
                Track(id="video-main", type=TrackType.VIDEO, clips=[clip]),
                Track(id="audio-main", type=TrackType.AUDIO, clips=[clip]),
            ],
        )
