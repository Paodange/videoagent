from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from video_agent.adapters.ffmpeg.preview import _seconds, _write_srt
from video_agent.runtime import resolve_executable
from video_agent.timeline import Clip, Timeline, TrackType


class ImportPackageError(RuntimeError):
    """表示剪映导入包生成失败。"""


def _run_ffmpeg(arguments: list[str]) -> None:
    """执行 FFmpeg 命令。

    参数:
        arguments: 传递给 FFmpeg 的命令参数。

    异常:
        ImportPackageError: FFmpeg 不可用或执行失败时抛出。
    """
    ffmpeg = resolve_executable("ffmpeg")
    if not ffmpeg:
        raise ImportPackageError("未找到 ffmpeg")
    result = subprocess.run(
        [ffmpeg, "-v", "error", *arguments],
        capture_output=True,
        check=False,
        text=True,
        timeout=600,
    )
    if result.returncode:
        raise ImportPackageError(result.stderr.strip() or "FFmpeg 执行失败")


def validate_supported_video_timeline(timeline: Timeline) -> list[Clip]:
    """校验并返回第一版剪映导入包支持的视频片段。

    参数:
        timeline: 待生成导入包的统一时间线。

    返回:
        按时间线开始时间排序的连续视频片段。

    异常:
        ImportPackageError: 视频轨数量、片段数量或片段布局超出第一版支持范围时抛出。
    """
    video_tracks = [track for track in timeline.tracks if track.type == TrackType.VIDEO]
    if len(video_tracks) != 1:
        raise ImportPackageError("第一版剪映导入包仅支持单条视频轨")
    video_clips = sorted(video_tracks[0].clips, key=lambda clip: clip.timeline_start_ms)
    if not video_clips:
        raise ImportPackageError("第一版剪映导入包要求至少包含一个视频片段")
    expected_start = 0
    for clip in video_clips:
        if clip.timeline_start_ms != expected_start:
            relation = "空隙" if clip.timeline_start_ms > expected_start else "重叠"
            raise ImportPackageError(f"第一版剪映导入包不支持视频片段{relation}")
        expected_start = clip.timeline_end_ms
    return video_clips


def prepare_import_package(timeline: Timeline, output: Path) -> Path:
    """将统一时间线转换为适合剪映 UI 自动导入的素材包。

    参数:
        timeline: 已通过校验的统一时间线。
        output: 新导入包目录路径。

    返回:
        生成的导入包绝对目录路径。

    异常:
        ImportPackageError: 输出目录已存在、素材缺失或预处理失败时抛出。
        OSError: 临时目录、导入包文件或目标目录无法创建和移动时抛出。
    """
    output = output.resolve()
    if output.exists():
        raise ImportPackageError(f"导入包目录已存在: {output}")
    video_clips = validate_supported_video_timeline(timeline)
    output.parent.mkdir(parents=True, exist_ok=True)
    # 临时目录与目标目录位于同一父目录，最终改名不会跨文件系统。
    working = Path(tempfile.mkdtemp(prefix=f".{output.name}-", dir=output.parent))
    try:
        _prepare_import_package(timeline, video_clips, working)
        working.replace(output)
    finally:
        # FFmpeg 或文件写入失败时清理全部半成品；成功改名后此路径已不存在。
        shutil.rmtree(working, ignore_errors=True)
    return output


def _prepare_import_package(timeline: Timeline, video_clips: list[Clip], output: Path) -> None:
    """在临时目录内生成剪映导入包内容。

    参数:
        timeline: 已通过校验的统一时间线。
        video_clips: 按时间线顺序排列的连续视频片段。
        output: 已创建的临时导入包目录。

    异常:
        ImportPackageError: 素材缺失或 FFmpeg 预处理失败时抛出。
        OSError: 导入包文件无法写入时抛出。
    """
    video_dir = output / "video"
    video_dir.mkdir()

    manifest: dict[str, object] = {
        "version": "1.0",
        "timeline_id": timeline.id,
        "canvas": timeline.canvas.model_dump(),
        "duration_ms": timeline.duration_ms,
        "video_clips": [],
    }
    for index, clip in enumerate(video_clips, 1):
        if clip.source is None or not clip.source.is_file():
            raise ImportPackageError(f"视频素材不存在: {clip.source}")
        target = video_dir / f"{index:03}-{clip.id}.mp4"
        # 预先裁剪并统一画布，使 UI 自动化只需按文件名顺序导入素材。
        _run_ffmpeg(
            [
                "-ss",
                _seconds(clip.source_start_ms),
                "-i",
                str(clip.source),
                "-t",
                _seconds(clip.duration_ms),
                "-vf",
                (
                    f"scale={timeline.canvas.width}:{timeline.canvas.height}:force_original_aspect_ratio=decrease,"
                    f"pad={timeline.canvas.width}:{timeline.canvas.height}:(ow-iw)/2:(oh-ih)/2"
                ),
                "-r",
                str(timeline.canvas.fps),
                "-an",
                "-y",
                str(target),
            ]
        )
        manifest["video_clips"].append(
            {
                "id": clip.id,
                "file": target.relative_to(output).as_posix(),
                "timeline_start_ms": clip.timeline_start_ms,
                "duration_ms": clip.duration_ms,
            }
        )
    base_video = output / "video-base.mp4"
    inputs = [item["file"] for item in manifest["video_clips"]]
    _run_ffmpeg(
        [
            *(argument for file in inputs for argument in ("-i", str(output / file))),
            "-filter_complex",
            "".join(f"[{index}:v]" for index in range(len(inputs)))
            + f"concat=n={len(inputs)}:v=1:a=0[video]",
            "-map",
            "[video]",
            "-an",
            "-y",
            str(base_video),
        ]
    )
    manifest["base_video"] = {"file": base_video.name, "timeline_start_ms": 0}

    audio_clips = [clip for track in timeline.tracks if track.type == TrackType.AUDIO for clip in track.clips]
    include_source_audio = any(clip.include_source_audio for clip in video_clips)
    if include_source_audio or audio_clips:
        target = output / "background-audio.wav"
        command, filters = [], []
        source_labels = []
        if include_source_audio:
            for clip_index, clip in enumerate(video_clips):
                label = f"source_a{clip_index}"
                source_labels.append(f"[{label}]")
                if not clip.include_source_audio:
                    filters.append(
                        "anullsrc=sample_rate=48000:channel_layout=stereo,"
                        f"atrim=duration={_seconds(clip.duration_ms)}[{label}]"
                    )
                    continue
                input_index = len(command) // 2
                command += ["-i", str(clip.source)]
                filters.append(
                    f"[{input_index}:a]atrim=start={_seconds(clip.source_start_ms)}:"
                    f"end={_seconds(clip.source_start_ms + clip.duration_ms)},"
                    "asetpts=PTS-STARTPTS,aresample=48000,"
                    f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={clip.volume}[{label}]"
                )
        audio_outputs = []
        if include_source_audio:
            filters.append(
                "".join(source_labels)
                + f"concat=n={len(video_clips)}:v=0:a=1[source_audio]"
            )
            audio_outputs.append("[source_audio]")
        for clip in audio_clips:
            if clip.source is None or not clip.source.is_file():
                raise ImportPackageError(f"音频素材不存在: {clip.source}")
            index = len(command) // 2
            command += ["-i", str(clip.source)]
            filters.append(
                f"[{index}:a]atrim=start={_seconds(clip.source_start_ms)}:"
                f"end={_seconds(clip.source_start_ms + clip.duration_ms)},"
                f"asetpts=PTS-STARTPTS,volume={clip.volume},adelay={clip.timeline_start_ms}:all=1[a{index}]"
            )
            audio_outputs.append(f"[a{index}]")
        filters.append(
            "".join(audio_outputs)
            + f"amix=inputs={len(audio_outputs)}:duration=longest,"
            f"atrim=duration={_seconds(timeline.duration_ms)}[audio]"
        )
        _run_ffmpeg([*command, "-filter_complex", ";".join(filters), "-map", "[audio]", "-y", str(target)])
        manifest["audio"] = {"file": target.name, "timeline_start_ms": 0}

    subtitle = output / "subtitles.srt"
    if _write_srt(timeline, subtitle):
        manifest["subtitle"] = {"file": subtitle.name}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
