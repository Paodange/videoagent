from __future__ import annotations

from pathlib import Path

from video_agent.adapters.jianying.import_package import ImportPackageError, _validate_supported_video_timeline
from video_agent.timeline import Timeline, TrackType


class DirectDraftError(RuntimeError):
    """表示旧版剪映明文草稿写入失败。"""


def _import_draft_lib():
    """延迟导入 pyJianYingDraft，未安装时抛出含安装指引的错误。

    返回:
        pyJianYingDraft 模块。

    异常:
        DirectDraftError: pyJianYingDraft 未安装时抛出。
    """
    try:
        import pyJianYingDraft as lib

        return lib
    except ImportError as exc:
        raise DirectDraftError(
            "pyJianYingDraft 未安装，无法写入旧版剪映草稿。"
            " 请运行: uv pip install 'video-agent[jianying-legacy]'"
        ) from exc


def _resolve_default_draft_root() -> Path:
    """返回剪映草稿根目录。

    返回:
        剪映标准草稿根目录路径。

    异常:
        DirectDraftError: 无法获得 LOCALAPPDATA 时抛出。
    """
    import os

    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        raise DirectDraftError("无法获得 LOCALAPPDATA，不能定位剪映草稿目录")
    return Path(local) / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"


class DirectDraftWriter:
    """将统一时间线直接写入旧版（< 6.0.0）剪映明文草稿目录。"""

    def __init__(self, draft_root: Path | None = None):
        """初始化直写模式草稿写入器。

        参数:
            draft_root: 草稿根目录；None 时使用剪映真实目录（测试注入用）。
        """
        self._draft_root = draft_root

    def write(self, timeline: Timeline, project_name: str) -> Path:
        """将统一时间线写入剪映原生草稿目录。

        参数:
            timeline: 待写入的统一时间线。
            project_name: 目标草稿名称（不含路径字符）。

        返回:
            已创建的草稿目录路径。

        异常:
            DirectDraftError: pyJianYingDraft 未安装、草稿已存在或时间线不受支持时抛出。
            OSError: 草稿目录无法创建时抛出。
        """
        try:
            video_clips = _validate_supported_video_timeline(timeline)
        except ImportPackageError as exc:
            raise DirectDraftError(str(exc)) from exc

        try:
            lib = _import_draft_lib()
        except DirectDraftError:
            raise
        except ImportError as exc:
            # 兼容测试侧直接替换 _import_draft_lib 并抛出 ImportError 的场景
            raise DirectDraftError(
                "pyJianYingDraft 未安装，无法写入旧版剪映草稿。"
                " 请运行: uv pip install 'video-agent[jianying-legacy]'"
            ) from exc

        root = self._draft_root if self._draft_root is not None else _resolve_default_draft_root()
        draft_path = root / project_name
        if draft_path.exists():
            raise DirectDraftError(f"草稿目录已存在: {draft_path}")

        draft_path.mkdir(parents=True)
        try:
            self._write_draft(timeline, video_clips, draft_path, lib)
        except DirectDraftError:
            raise
        except Exception as exc:
            raise DirectDraftError(f"pyJianYingDraft 写入失败: {exc}") from exc
        return draft_path

    def _write_draft(self, timeline, video_clips, draft_path, lib) -> None:
        """调用 pyJianYingDraft 构建草稿内容并写入目标目录。

        参数:
            timeline: 已校验的统一时间线。
            video_clips: 按时间顺序排列的视频片段列表。
            draft_path: 已创建的草稿目录路径。
            lib: pyJianYingDraft 模块。
        """
        # 时间单位：ms × 1000 = 微秒（剪映内部单位）
        script = lib.Script_file(
            timeline.canvas.width,
            timeline.canvas.height,
            int(timeline.canvas.fps),
        )

        for clip in video_clips:
            if clip.source is None or not clip.source.is_file():
                raise DirectDraftError(f"视频素材不存在: {clip.source}")
            segment = lib.Video_segment(
                str(clip.source),
                lib.Timerange(clip.source_start_ms * 1000, clip.duration_ms * 1000),
                target_timerange=lib.Timerange(clip.timeline_start_ms * 1000, clip.duration_ms * 1000),
            )
            script.add_segment(segment)

        for track in timeline.tracks:
            if track.type != TrackType.AUDIO:
                continue
            for clip in track.clips:
                if clip.source is None or not clip.source.is_file():
                    raise DirectDraftError(f"音频素材不存在: {clip.source}")
                segment = lib.Audio_segment(
                    str(clip.source),
                    lib.Timerange(clip.source_start_ms * 1000, clip.duration_ms * 1000),
                    target_timerange=lib.Timerange(clip.timeline_start_ms * 1000, clip.duration_ms * 1000),
                    volume=clip.volume,
                )
                script.add_segment(segment)

        for track in timeline.tracks:
            if track.type != TrackType.SUBTITLE:
                continue
            for clip in track.clips:
                segment = lib.Text_segment(
                    clip.text or "",
                    lib.Timerange(clip.timeline_start_ms * 1000, clip.duration_ms * 1000),
                )
                script.add_segment(segment)

        script.dumps(str(draft_path))
