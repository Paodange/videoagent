from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from video_agent.timeline import Clip, Timeline, TrackType


class JianyingExportError(RuntimeError):
    """表示剪映草稿导出失败。"""


@dataclass(frozen=True)
class CapCutCliAdapter:
    """使用 capcut-cli 将统一时间线导出为剪映草稿。"""

    command: tuple[str, ...] = field(
        default_factory=lambda: (shutil.which("npx") or "npx", "--yes", "capcut-cli@0.9.0")
    )

    @staticmethod
    def _validate_template(template_path: Path) -> None:
        """校验模板是否可由 capcut-cli 安全修改。

        参数:
            template_path: 需要校验的剪映模板目录。

        异常:
            JianyingExportError: 模板不存在、已加密或已知不兼容时抛出。
        """
        if not template_path.is_dir():
            raise JianyingExportError(f"剪映模板目录不存在: {template_path}")
        content = template_path / "draft_content.json"
        if content.is_file() and not content.read_text(encoding="utf-8").lstrip().startswith("{"):
            raise JianyingExportError("剪映模板内容已加密，capcut-cli 无法修改")
        info = template_path / "draft_info.json"
        if info.is_file():
            raw = info.read_text(encoding="utf-8")
            if '"app_version": "5.9.0"' in raw and '"os": "mac"' in raw:
                raise JianyingExportError("已拒绝使用与 Windows 剪映 10.7 不兼容的 JianYing 5.9 macOS 模板")

    def _run(self, arguments: list[str], cwd: Path) -> dict[str, object]:
        """执行 capcut-cli 并解析 JSON 结果。

        参数:
            arguments: 传递给 capcut-cli 的命令参数。
            cwd: 命令工作目录。

        返回:
            capcut-cli 返回的 JSON 对象。

        异常:
            JianyingExportError: 命令执行失败或返回无效 JSON 时抛出。
        """
        try:
            result = subprocess.run(
                [*self.command, *arguments, "--jianying"],
                cwd=cwd,
                capture_output=True,
                check=False,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
        except OSError as exc:
            raise JianyingExportError(f"无法启动 capcut-cli: {exc}") from exc
        if result.returncode:
            raise JianyingExportError(result.stderr.strip() or result.stdout.strip() or "capcut-cli 执行失败")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise JianyingExportError("capcut-cli 返回了无效 JSON") from exc

    @staticmethod
    def _time(milliseconds: int) -> str:
        """将毫秒转换为 capcut-cli 时间参数。

        参数:
            milliseconds: 需要转换的毫秒数。

        返回:
            以 `ms` 结尾的时间参数。
        """
        return f"{milliseconds}ms"

    @staticmethod
    def _source(clip: Clip) -> str:
        """生成 capcut-cli 可正确识别的 Windows 素材路径。

        参数:
            clip: 需要导出的媒体片段。

        返回:
            Windows 扩展绝对路径；capcut-cli 会将素材复制到草稿内部。

        异常:
            JianyingExportError: 素材文件不存在时抛出。
        """
        if clip.source is None or not clip.source.resolve().is_file():
            raise JianyingExportError(f"素材文件不存在: {clip.source}")
        # capcut-cli 仅用 `/` 判断绝对路径；扩展路径可绕过其 Windows 盘符判断缺陷。
        return f"//?/{clip.source.resolve().as_posix()}"

    def export(self, timeline: Timeline, draft_path: Path, template_path: Path) -> Path:
        """将统一时间线导出为剪映草稿。

        参数:
            timeline: 已通过校验的统一时间线。
            draft_path: 新剪映草稿目录路径。
            template_path: 与目标剪映版本兼容的基准模板目录。

        返回:
            生成的剪映草稿目录绝对路径。

        异常:
            JianyingExportError: 模板无效、草稿已存在或导出失败时抛出。
        """
        draft_path, template_path = draft_path.resolve(), template_path.resolve()
        self._validate_template(template_path)
        if draft_path.exists():
            raise JianyingExportError(f"剪映草稿目录已存在: {draft_path}")

        cwd, project = draft_path.parent, draft_path.name
        cwd.mkdir(parents=True, exist_ok=True)
        self._run(["init", project, "--template", str(template_path), "--drafts", "."], cwd)

        for track in timeline.tracks:
            for clip in sorted(track.clips, key=lambda item: item.timeline_start_ms):
                if track.type == TrackType.SUBTITLE:
                    self._run(
                        ["add-text", project, self._time(clip.timeline_start_ms), self._time(clip.duration_ms), clip.text or ""],
                        cwd,
                    )
                    continue
                if track.type not in {TrackType.VIDEO, TrackType.IMAGE, TrackType.AUDIO}:
                    continue
                action = "add-audio" if track.type == TrackType.AUDIO else "add-video"
                arguments = [
                    action,
                    project,
                    self._source(clip),
                    self._time(clip.timeline_start_ms),
                    self._time(clip.duration_ms),
                ]
                if track.type == TrackType.AUDIO:
                    arguments += ["--volume", str(clip.volume)]
                result = self._run(arguments, cwd)
                if clip.source_start_ms:
                    self._run(
                        [
                            "trim",
                            project,
                            str(result["segment_id"]),
                            self._time(clip.source_start_ms),
                            self._time(clip.duration_ms),
                        ],
                        cwd,
                    )

        self._run(["lint", project, "--no-check-paths"], cwd)
        return draft_path
