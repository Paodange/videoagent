from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from video_agent.adapters.jianying.version import (
    JianyingVersionInfo,
    detect_jianying_version,
    draft_project_path,
)


def test_version_info_supports_direct_write_when_not_encrypted():
    info = JianyingVersionInfo(
        version=(5, 9, 0),
        encrypted_drafts=False,
        detection_method="executable",
        executable_path=Path("JianyingPro.exe"),
    )
    assert info.supports_direct_write is True


def test_version_info_no_direct_write_when_encrypted():
    info = JianyingVersionInfo(
        version=(10, 7, 0),
        encrypted_drafts=True,
        detection_method="executable",
        executable_path=Path("JianyingPro.exe"),
    )
    assert info.supports_direct_write is False


def test_detect_returns_unknown_on_non_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    info = detect_jianying_version(
        executable_path=Path("/nonexistent/JianyingPro.exe"),
        draft_root=Path("/nonexistent/drafts"),
    )
    assert info.detection_method == "unknown"
    assert info.encrypted_drafts is True
    assert info.version is None


def test_detect_reads_version_from_exe_below_threshold(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"
    exe.write_bytes(b"fake_exe")

    with patch("video_agent.adapters.jianying.version._read_exe_version", return_value=(5, 9, 0)):
        info = detect_jianying_version(executable_path=exe, draft_root=tmp_path / "drafts")

    assert info.version == (5, 9, 0)
    assert info.encrypted_drafts is False
    assert info.detection_method == "executable"
    assert info.supports_direct_write is True


def test_detect_reads_version_from_exe_at_threshold(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"
    exe.write_bytes(b"fake_exe")

    with patch("video_agent.adapters.jianying.version._read_exe_version", return_value=(6, 0, 0)):
        info = detect_jianying_version(executable_path=exe, draft_root=tmp_path / "drafts")

    assert info.version == (6, 0, 0)
    assert info.encrypted_drafts is True
    assert info.detection_method == "executable"
    assert info.supports_direct_write is False


def test_detect_falls_back_to_plaintext_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"  # 不创建文件，exe 检测失败
    draft_root = tmp_path / "drafts"
    (draft_root / "my-project").mkdir(parents=True)
    (draft_root / "my-project" / "draft_content.json").write_bytes(b'{"segments": []}')

    info = detect_jianying_version(executable_path=exe, draft_root=draft_root)

    assert info.detection_method == "draft_content"
    assert info.encrypted_drafts is False
    assert info.version is None


def test_detect_falls_back_to_encrypted_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    exe = tmp_path / "JianyingPro.exe"
    draft_root = tmp_path / "drafts"
    (draft_root / "my-project").mkdir(parents=True)
    (draft_root / "my-project" / "draft_content.json").write_bytes(b"\x00encrypted_binary_content")

    info = detect_jianying_version(executable_path=exe, draft_root=draft_root)

    assert info.detection_method == "draft_content"
    assert info.encrypted_drafts is True


def test_detect_returns_unknown_when_both_steps_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    info = detect_jianying_version(
        executable_path=tmp_path / "missing.exe",
        draft_root=tmp_path / "empty_drafts",
    )
    assert info.detection_method == "unknown"
    assert info.encrypted_drafts is True


def test_draft_project_path_rejects_path_traversal(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")
    with pytest.raises(RuntimeError, match="不能为空或包含路径字符"):
        draft_project_path("../其他草稿")


def test_draft_project_path_rejects_dotdot(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")
    with pytest.raises(RuntimeError, match="不能为空或包含路径字符"):
        draft_project_path("..")


def test_draft_project_path_rejects_empty(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")
    with pytest.raises(RuntimeError, match="不能为空或包含路径字符"):
        draft_project_path("")


def test_draft_project_path_returns_correct_path(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")
    result = draft_project_path("我的草稿")
    assert result.name == "我的草稿"
    assert "JianyingPro" in str(result)
    assert "com.lveditor.draft" in str(result)
