import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from video_agent.adapters.jianying import CapCutCliAdapter, JianyingExportError
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType


def test_export_uses_relative_media_path(tmp_path: Path, monkeypatch) -> None:
    """验证剪映适配器使用相对素材路径并执行结构检查。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    media, template, draft = tmp_path / "media.mp4", tmp_path / "template", tmp_path / "drafts" / "demo"
    media.write_bytes(b"media")
    template.mkdir()
    calls: list[tuple[list[str], Path]] = []

    def fake_run(command: list[str], **kwargs) -> CompletedProcess[str]:
        """记录外部命令并返回模拟成功结果。

        参数:
            command: 模拟执行的命令参数。
            kwargs: subprocess.run 的其他参数。

        返回:
            包含模拟 JSON 输出的成功结果。
        """
        calls.append((command, kwargs["cwd"]))
        return CompletedProcess(command, 0, json.dumps({"ok": True, "segment_id": "segment-1"}), "")

    monkeypatch.setattr("video_agent.adapters.jianying.capcut_cli.subprocess.run", fake_run)
    timeline = Timeline(
        id="jianying-test",
        canvas=Canvas(width=1080, height=1920, fps=30),
        tracks=[
            Track(
                id="video",
                type=TrackType.VIDEO,
                clips=[Clip(id="clip", source=media, timeline_start_ms=0, duration_ms=1000)],
            )
        ],
    )

    assert CapCutCliAdapter(command=("capcut",)).export(timeline, draft, template) == draft.resolve()
    add_video = next(command for command, _ in calls if "add-video" in command)
    assert str(media.resolve()) not in add_video
    assert any(item.startswith("//?/") for item in add_video)
    assert any("lint" in command for command, _ in calls)


def test_export_rejects_known_incompatible_template(tmp_path: Path) -> None:
    """验证适配器拒绝已知不兼容的旧版 macOS 模板。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    template = tmp_path / "template"
    template.mkdir()
    (template / "draft_info.json").write_text(
        '{"app_version": "5.9.0", "os": "mac"}',
        encoding="utf-8",
    )
    timeline = Timeline(id="test", canvas=Canvas(width=1080, height=1920, fps=30))

    with pytest.raises(JianyingExportError, match="不兼容"):
        CapCutCliAdapter(command=("capcut",)).export(timeline, tmp_path / "draft", template)


def test_export_rejects_encrypted_template(tmp_path: Path) -> None:
    """验证适配器拒绝无法修改的加密模板。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    template = tmp_path / "template"
    template.mkdir()
    (template / "draft_content.json").write_text("H6B36EncryptedPayload", encoding="utf-8")
    timeline = Timeline(id="test", canvas=Canvas(width=1080, height=1920, fps=30))

    with pytest.raises(JianyingExportError, match="已加密"):
        CapCutCliAdapter(command=("capcut",)).export(timeline, tmp_path / "draft", template)
