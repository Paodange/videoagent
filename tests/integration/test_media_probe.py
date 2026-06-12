from pathlib import Path
import subprocess

from video_agent.media import probe_media


def test_probe_generated_video(tmp_path: Path) -> None:
    """验证 Media Probe 能够读取真实测试视频。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    video = tmp_path / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x240:d=1",
            "-c:v",
            "libx264",
            "-y",
            str(video),
        ],
        check=True,
        timeout=30,
    )

    info = probe_media(video)

    assert 900 <= (info.duration_ms or 0) <= 1100
    assert info.streams[0].type == "video"
    assert info.streams[0].width == 320
    assert info.streams[0].height == 240

