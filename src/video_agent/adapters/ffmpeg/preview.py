from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from video_agent.timeline import Timeline, TrackType
from video_agent.runtime import resolve_executable


class PreviewRenderError(RuntimeError):
    """表示 FFmpeg 预览渲染失败。"""


def _seconds(milliseconds: int) -> str:
    """将毫秒转换为 FFmpeg 使用的秒数字符串。

    参数:
        milliseconds: 需要转换的毫秒数。

    返回:
        最多保留三位小数的秒数字符串。
    """
    return f"{milliseconds / 1000:.3f}"


def _srt_time(milliseconds: int) -> str:
    """将毫秒转换为 SRT 时间字符串。

    参数:
        milliseconds: 需要转换的毫秒数。

    返回:
        `HH:MM:SS,mmm` 格式的时间字符串。
    """
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def _write_srt(timeline: Timeline, path: Path) -> bool:
    """将时间线字幕写入临时 SRT 文件。

    参数:
        timeline: 包含字幕轨的统一时间线。
        path: 临时 SRT 文件路径。

    返回:
        写入至少一条字幕时返回 True，否则返回 False。
    """
    clips = sorted(
        (clip for track in timeline.tracks if track.type == TrackType.SUBTITLE for clip in track.clips),
        key=lambda clip: clip.timeline_start_ms,
    )
    if not clips:
        return False
    blocks = [
        f"{index}\n{_srt_time(clip.timeline_start_ms)} --> {_srt_time(clip.timeline_end_ms)}\n{clip.text}\n"
        for index, clip in enumerate(clips, 1)
    ]
    path.write_text("\n".join(blocks), encoding="utf-8")
    return True


def _filter_path(path: Path) -> str:
    """转义 FFmpeg 滤镜表达式中的 Windows 文件路径。

    参数:
        path: 需要传入滤镜的本地文件路径。

    返回:
        可用于 FFmpeg 滤镜参数的路径字符串。
    """
    return str(path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def render_preview(timeline: Timeline, output: Path) -> Path:
    """根据统一时间线渲染视频、背景音频和基础字幕预览。

    参数:
        timeline: 已通过校验的统一时间线。
        output: 预览视频输出路径。

    返回:
        渲染完成后的绝对输出路径。

    异常:
        PreviewRenderError: FFmpeg 不可用、时间线暂不支持或渲染失败时抛出。
    """
    ffmpeg = resolve_executable("ffmpeg")
    video_tracks = [track for track in timeline.tracks if track.type == TrackType.VIDEO]
    audio_clips = [clip for track in timeline.tracks if track.type == TrackType.AUDIO for clip in track.clips]
    if not ffmpeg:
        raise PreviewRenderError("未找到 ffmpeg")
    if len(video_tracks) != 1 or not video_tracks[0].clips:
        raise PreviewRenderError("当前仅支持包含片段的单视频轨时间线")

    video_clips = sorted(video_tracks[0].clips, key=lambda clip: clip.timeline_start_ms)
    include_source_audio = any(clip.include_source_audio for clip in video_clips)
    media_clips = video_clips + audio_clips
    if any(clip.source is None or not clip.source.is_file() for clip in media_clips):
        raise PreviewRenderError("视频或音频片段源文件不存在")
    if any(
        current.timeline_start_ms != previous.timeline_end_ms
        for previous, current in zip(video_clips, video_clips[1:])
    ):
        raise PreviewRenderError("当前预览渲染暂不支持片段间空隙")

    # 每个片段独立裁剪和适配画布，再通过 concat 生成稳定的单轨预览。
    filters = []
    command = [ffmpeg, "-v", "error"]
    for index, clip in enumerate(media_clips):
        command += ["-i", str(clip.source)]
        if index >= len(video_clips):
            filters.append(
                f"[{index}:a]atrim=start={_seconds(clip.source_start_ms)}:"
                f"end={_seconds(clip.source_start_ms + clip.duration_ms)},"
                f"asetpts=PTS-STARTPTS,volume={clip.volume},adelay={clip.timeline_start_ms}:all=1[a{index}]"
            )
            continue
        start = _seconds(clip.source_start_ms)
        end = _seconds(clip.source_start_ms + clip.duration_ms)
        filters.append(
            f"[{index}:v]trim=start={start}:end={end},setpts=PTS-STARTPTS,"
            f"scale={timeline.canvas.width}:{timeline.canvas.height}:force_original_aspect_ratio=decrease,"
            f"pad={timeline.canvas.width}:{timeline.canvas.height}:(ow-iw)/2:(oh-ih)/2[v{index}]"
        )
        if include_source_audio:
            if clip.include_source_audio:
                filters.append(
                    f"[{index}:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS,"
                    f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                    f"volume={clip.volume}[source_a{index}]"
                )
            else:
                filters.append(
                    "anullsrc=sample_rate=48000:channel_layout=stereo,"
                    f"atrim=duration={_seconds(clip.duration_ms)}[source_a{index}]"
                )
    filters.append(
        "".join(f"[v{index}]" for index in range(len(video_clips)))
        + f"concat=n={len(video_clips)}:v=1:a=0[video]"
    )
    audio_output = None
    if include_source_audio:
        filters.append(
            "".join(f"[source_a{index}]" for index in range(len(video_clips)))
            + f"concat=n={len(video_clips)}:v=0:a=1[source_audio]"
        )
        audio_output = "source_audio"
    if audio_clips:
        audio_indexes = range(len(video_clips), len(media_clips))
        filters.append(
            "".join(f"[a{index}]" for index in audio_indexes)
            + f"amix=inputs={len(audio_clips)}:duration=longest,"
            f"atrim=duration={_seconds(timeline.duration_ms)}[background_audio]"
        )
        if audio_output:
            filters.append(
                f"[{audio_output}][background_audio]amix=inputs=2:duration=longest,"
                f"atrim=duration={_seconds(timeline.duration_ms)}[audio]"
            )
            audio_output = "audio"
        else:
            audio_output = "background_audio"

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="video-agent-") as directory:
        subtitle_path = Path(directory) / "subtitles.srt"
        video_output = "video"
        if _write_srt(timeline, subtitle_path):
            filters.append(f"[video]subtitles=filename='{_filter_path(subtitle_path)}'[video_subtitled]")
            video_output = "video_subtitled"
        result = subprocess.run(
            command
            + [
                "-filter_complex",
                ";".join(filters),
                "-map",
                f"[{video_output}]",
                *(["-map", f"[{audio_output}]"] if audio_output else ["-an"]),
                "-r",
                str(timeline.canvas.fps),
                "-t",
                _seconds(timeline.duration_ms),
                "-y",
                str(output),
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=600,
        )
    if result.returncode:
        raise PreviewRenderError(result.stderr.strip() or "FFmpeg 预览渲染失败")
    return output
