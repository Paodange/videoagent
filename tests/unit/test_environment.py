from video_agent.environment import inspect_environment


def test_environment_detects_required_dependencies() -> None:
    """验证环境检测能够识别 FFmpeg 与 FFprobe。"""
    report = inspect_environment()

    assert {item.name for item in report.dependencies} == {"ffmpeg", "ffprobe"}
    assert report.ready
