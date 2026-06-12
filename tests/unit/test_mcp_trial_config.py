from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_agent.mcp import server


def _write_trial_config(
    tmp_path: Path,
    materials_root: Path,
    output_root: Path,
    *,
    mode: str = "offline",
    allow_cloud_model: bool = False,
    allow_remote_visual_analysis: bool = False,
) -> Path:
    """写入 MCP Server 试用配置。

    参数:
        tmp_path: pytest 提供的临时目录。
        materials_root: 允许读取的素材根目录。
        output_root: 允许写入的输出根目录。
        mode: 模型运行模式。
        allow_cloud_model: 是否允许云模型。
        allow_remote_visual_analysis: 是否允许远程视觉分析。

    返回:
        已写入的试用配置路径。
    """
    path = tmp_path / f"trial-{mode}-{allow_remote_visual_analysis}.json"
    path.write_text(
        json.dumps(
            {
                "mode": mode,
                "allowed_material_roots": [str(materials_root)],
                "allowed_output_roots": [str(output_root)],
                "allow_cloud_model": allow_cloud_model,
                "allow_remote_visual_analysis": allow_remote_visual_analysis,
            }
        ),
        encoding="utf-8",
    )
    return path


def test_project_directories_keep_development_compatibility_without_config(
    tmp_path: Path, monkeypatch
) -> None:
    """验证未指定 TrialConfig 时保持不强制目录根授权的开发行为。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials = tmp_path / "materials"
    materials.mkdir()
    monkeypatch.delenv("VIDEO_AGENT_TRIAL_CONFIG", raising=False)
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))

    project = server.project_create("开发项目", str(materials), str(tmp_path / "output"))

    assert project["materials_dir"] == str(materials.resolve())
    assert Path(project["output_dir"]).is_dir()


def test_project_create_and_update_enforce_approved_roots(
    tmp_path: Path, monkeypatch
) -> None:
    """验证显式 TrialConfig 允许批准目录并拒绝创建和更新越权目录。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials_root = tmp_path / "approved-materials"
    output_root = tmp_path / "approved-output"
    materials = materials_root / "project"
    finished = materials_root / "finished"
    materials.mkdir(parents=True)
    finished.mkdir()
    output_root.mkdir()
    config = _write_trial_config(tmp_path, materials_root, output_root)
    monkeypatch.setenv("VIDEO_AGENT_TRIAL_CONFIG", str(config))
    monkeypatch.setenv("VIDEO_AGENT_DATA_DIR", str(tmp_path / "data"))

    project = server.project_create(
        "批准项目",
        str(materials),
        str(output_root / "new" / "output"),
        str(finished),
    )

    assert Path(project["output_dir"]).is_dir()
    with pytest.raises(PermissionError, match="materials"):
        server.project_create("越权", str(tmp_path), str(output_root / "other"))
    outside = tmp_path / "outside-finished"
    outside.mkdir()
    with pytest.raises(PermissionError, match="finished"):
        server.project_update(project["id"], finished_videos_dir=str(outside))


def test_nonexistent_output_below_symlink_escape_is_denied(
    tmp_path: Path, monkeypatch
) -> None:
    """验证尚未创建的输出目录也会解析已有符号链接父目录并拒绝逃逸。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials_root = tmp_path / "materials"
    output_root = tmp_path / "output"
    outside = tmp_path / "outside"
    materials_root.mkdir()
    output_root.mkdir()
    outside.mkdir()
    link = output_root / "escaped"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("当前环境不允许创建目录符号链接")
    config = _write_trial_config(tmp_path, materials_root, output_root)
    monkeypatch.setenv("VIDEO_AGENT_TRIAL_CONFIG", str(config))

    with pytest.raises(PermissionError, match="output"):
        server.project_create("逃逸", str(materials_root), str(link / "new-output"))


def test_offline_and_local_model_permissions_prevent_remote_gateway_creation(
    tmp_path: Path, monkeypatch
) -> None:
    """验证 offline 禁止模型且 local_model 拒绝远程地址、允许本机地址。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials_root = tmp_path / "materials"
    output_root = tmp_path / "output"
    materials_root.mkdir()
    output_root.mkdir()
    created: list[object] = []
    monkeypatch.setenv("VIDEO_AGENT_MODEL", "test-model")
    monkeypatch.setattr(
        server,
        "OpenAICompatibleModelGateway",
        lambda config: created.append(config) or object(),
    )

    offline = _write_trial_config(tmp_path, materials_root, output_root)
    monkeypatch.setenv("VIDEO_AGENT_TRIAL_CONFIG", str(offline))
    monkeypatch.setenv("VIDEO_AGENT_MODEL_BASE_URL", "https://models.example/v1")
    gateway, reason = server._create_model_gateway()
    assert gateway is None
    assert "offline" in reason
    assert not created

    local = _write_trial_config(
        tmp_path, materials_root, output_root, mode="local_model"
    )
    monkeypatch.setenv("VIDEO_AGENT_TRIAL_CONFIG", str(local))
    gateway, reason = server._create_model_gateway()
    assert gateway is None
    assert "local_model" in reason
    assert not created

    monkeypatch.setenv("VIDEO_AGENT_MODEL_BASE_URL", "http://[::1]:11434/v1")
    gateway, reason = server._create_model_gateway()
    assert gateway is not None
    assert reason is None
    assert len(created) == 1


def test_remote_visual_analysis_requires_trial_and_project_permissions(
    tmp_path: Path, monkeypatch
) -> None:
    """验证远程视觉分析同时要求 TrialConfig 与项目显式许可。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    materials_root = tmp_path / "materials"
    output_root = tmp_path / "output"
    materials_root.mkdir()
    output_root.mkdir()
    created: list[bool] = []
    monkeypatch.setenv("VIDEO_AGENT_VISION_BASE_URL", "https://vision.example/v1")
    monkeypatch.setenv("VIDEO_AGENT_VISION_MODEL", "vision-model")
    monkeypatch.setattr(
        server, "_create_visual_analyzer", lambda: created.append(True) or object()
    )

    trial_denied = _write_trial_config(
        tmp_path,
        materials_root,
        output_root,
        mode="cloud_model",
        allow_cloud_model=True,
    )
    monkeypatch.setenv("VIDEO_AGENT_TRIAL_CONFIG", str(trial_denied))
    analyzer, reason = server._create_project_visual_analyzer(
        {"allow_remote_visual_analysis": True}
    )
    assert analyzer is None
    assert "TrialConfig" in reason

    trial_allowed = _write_trial_config(
        tmp_path,
        materials_root,
        output_root,
        mode="cloud_model",
        allow_cloud_model=True,
        allow_remote_visual_analysis=True,
    )
    monkeypatch.setenv("VIDEO_AGENT_TRIAL_CONFIG", str(trial_allowed))
    analyzer, reason = server._create_project_visual_analyzer(
        {"allow_remote_visual_analysis": False}
    )
    assert analyzer is None
    assert "项目未授权" in reason
    assert not created

    analyzer, reason = server._create_project_visual_analyzer(
        {"allow_remote_visual_analysis": True}
    )
    assert analyzer is not None
    assert reason is None
    assert created == [True]


def test_model_error_message_redacts_environment_api_keys(monkeypatch) -> None:
    """验证模型错误写入记录前会移除环境变量 API key。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("VIDEO_AGENT_MODEL_API_KEY", "plain-short-secret")

    message = server._safe_error_message(RuntimeError("failed plain-short-secret"))

    assert "plain-short-secret" not in message
    assert "[REDACTED]" in message
