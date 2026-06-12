from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from video_agent.cli import app
from video_agent import diagnostics as diagnostics_mod
from video_agent.adapters.jianying.version import JianyingVersionInfo
from video_agent.diagnostics import collect_diagnostics, doctor_report


def test_doctor_json_reports_required_safe_statuses(tmp_path: Path, monkeypatch) -> None:
    """验证 doctor JSON 包含必需状态且不泄漏本地路径。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    data_dir = tmp_path / "private-data"
    config_path = tmp_path / "private-config.json"
    config_path.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("VIDEO_AGENT_CONFIG", str(config_path))

    result = CliRunner().invoke(app, ["doctor", "--json"])

    assert result.exit_code in {0, 1}
    payload = json.loads(result.stdout)
    assert {"version", "python", "dependencies", "config", "sqlite_data", "jianying", "ready"} <= (
        payload.keys()
    )
    assert {"ffmpeg", "ffprobe"} <= payload["dependencies"].keys()
    assert payload["config"]["exists"]
    assert payload["sqlite_data"]["writable"]
    assert str(tmp_path) not in result.stdout


def test_collect_diagnostics_only_contains_redacted_doctor_and_counts(
    tmp_path: Path, monkeypatch
) -> None:
    """验证诊断包仅包含脱敏状态和聚合数量。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    data_dir = tmp_path / "secret-data"
    data_dir.mkdir()
    database = data_dir / "records.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE records(kind TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?)",
            ("tasks", "task-1", '{"prompt":"private prompt","path":"C:\\\\private\\\\shot.png"}'),
        )
    monkeypatch.setenv("VIDEO_AGENT_MODEL_API_KEY", "sk-super-secret-value")
    output = tmp_path / "diagnostics.zip"

    collect_diagnostics(output, data_dir=data_dir, config_path=tmp_path / "secret-config.json")

    with zipfile.ZipFile(output) as archive:
        assert archive.namelist() == ["diagnostics.json"]
        content = archive.read("diagnostics.json").decode()
    payload = json.loads(content)
    assert set(payload) == {"doctor", "record_counts"}
    assert payload["record_counts"] == {"tasks": 1}
    assert "private prompt" not in content
    assert "sk-super-secret-value" not in content
    assert str(tmp_path) not in content


def test_doctor_report_redacts_dependency_version_paths(tmp_path: Path, monkeypatch) -> None:
    """验证底层依赖版本文本中的绝对路径也会被脱敏。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    from video_agent import diagnostics
    from video_agent.environment import DependencyStatus, EnvironmentReport

    report = EnvironmentReport(
        operating_system="ignored",
        python_version="ignored",
        dependencies=[
            DependencyStatus("ffmpeg", True, r"C:\private\ffmpeg.exe", r"ffmpeg C:\private\build"),
            DependencyStatus("ffprobe", True, r"C:\private\ffprobe.exe", "ffprobe 1"),
        ],
    )
    monkeypatch.setattr(diagnostics, "inspect_environment", lambda: report)

    content = json.dumps(doctor_report(tmp_path / "data", tmp_path / "config.json"))

    assert r"C:\private" not in content


def test_doctor_report_includes_jianying_version_fields(tmp_path, monkeypatch):
    """验证 doctor_report 在 jianying 部分包含版本检测字段。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    mock_info = JianyingVersionInfo(
        version=(10, 7, 0),
        encrypted_drafts=True,
        detection_method="executable",
        executable_path=None,
    )
    monkeypatch.setattr(diagnostics_mod, "_build_jianying_section", lambda: {
        "platform_supported": True,
        "automation_available": False,
        "direct_write_available": False,
        "version": "10.7.0",
        "detection_method": "executable",
        "encrypted_drafts": True,
        "export_strategy": "import_package",
    })

    report = doctor_report(data_dir=tmp_path / "data", config_path=tmp_path / "cfg.json")

    jianying = report["jianying"]
    assert jianying["version"] == "10.7.0"
    assert jianying["detection_method"] == "executable"
    assert jianying["encrypted_drafts"] is True
    assert jianying["export_strategy"] == "import_package"
    assert "direct_write_available" in jianying


def test_doctor_report_jianying_direct_write_strategy(tmp_path, monkeypatch):
    """旧版剪映检测结果应报告 direct_write 策略。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setattr(diagnostics_mod, "_build_jianying_section", lambda: {
        "platform_supported": True,
        "automation_available": False,
        "direct_write_available": True,
        "version": "5.9.0",
        "detection_method": "executable",
        "encrypted_drafts": False,
        "export_strategy": "direct_write",
    })

    report = doctor_report(data_dir=tmp_path / "data", config_path=tmp_path / "cfg.json")

    assert report["jianying"]["export_strategy"] == "direct_write"
    assert report["jianying"]["version"] == "5.9.0"
