import json
from pathlib import Path

import pytest

from video_agent.desktop_settings import (
    authorize_desktop_workspace,
    complete_desktop_requirements,
    get_desktop_model_settings,
    parse_desktop_edit_revision,
    parse_desktop_generation_requirement,
    test_desktop_model_settings as check_desktop_model_settings,
    update_desktop_model_settings,
)
from video_agent.runtime import DesktopConfig, load_desktop_config, save_desktop_config
from video_agent.storage import SQLiteRecordStore


def _keep_environment(config: DesktopConfig) -> DesktopConfig:
    """在配置测试中跳过对进程全局环境变量的修改。

    参数:
        config: 刚保存的桌面配置。

    返回:
        未修改的桌面配置。
    """
    return config


def _write_offline_config(tmp_path: Path, monkeypatch) -> None:
    """在临时用户目录写入离线桌面配置。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    save_desktop_config(
        DesktopConfig(
            materials_dir=tmp_path / "materials",
            output_dir=tmp_path / "output",
        )
    )


def test_update_model_settings_saves_key_but_returns_redacted_state(
    tmp_path: Path, monkeypatch
) -> None:
    """验证模型设置保存明文Key但桌面协议只返回配置状态。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )

    public = update_desktop_model_settings(
        {
            "mode": "cloud_model",
            "provider": "bailian",
            "base_url": "https://example.com/v1",
            "model": "qwen-plus",
            "api_key": "secret-key",
            "whisper_model": "small",
            "require_ai_narrative": True,
        }
    )

    saved = load_desktop_config()
    assert saved is not None
    assert saved.model_api_key == "secret-key"
    assert saved.require_ai_narrative is True
    assert public["api_key_configured"] is True
    assert "api_key" not in public
    assert get_desktop_model_settings() == public


def test_authorize_workspace_updates_material_and_output_trial_roots(
    tmp_path: Path, monkeypatch
) -> None:
    """验证原生选择的素材目录和桌面输出目录同步写入安全授权。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )
    selected = tmp_path / "selected-materials"
    selected.mkdir()
    desktop_output = tmp_path / "desktop-output"

    result = authorize_desktop_workspace(str(selected), str(desktop_output))

    saved = load_desktop_config()
    assert saved is not None
    assert saved.materials_dir == selected.resolve()
    assert saved.output_dir == desktop_output.resolve()
    trial_path = tmp_path / "local" / "SuperAgent" / "trial.json"
    trial = json.loads(trial_path.read_text(encoding="utf-8"))
    assert trial["allowed_material_roots"] == [str(selected.resolve())]
    assert trial["allowed_output_roots"] == [str(desktop_output.resolve())]
    assert result == {
        "materials_dir": str(selected.resolve()),
        "output_dir": str(desktop_output.resolve()),
    }


def test_update_model_settings_preserves_existing_key_when_input_is_blank(
    tmp_path: Path, monkeypatch
) -> None:
    """验证设置页不重复填写Key时保留已有凭据。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )
    first = {
        "mode": "cloud_model",
        "provider": "custom",
        "base_url": "https://example.com/v1",
        "model": "model-a",
        "api_key": "saved-key",
        "whisper_model": "",
        "require_ai_narrative": False,
    }
    update_desktop_model_settings(first)

    update_desktop_model_settings({**first, "model": "model-b", "api_key": ""})

    saved = load_desktop_config()
    assert saved is not None
    assert saved.model == "model-b"
    assert saved.model_api_key == "saved-key"


def test_model_connection_uses_unsaved_settings_and_existing_key(
    tmp_path: Path, monkeypatch
) -> None:
    """验证连接测试使用界面草稿及配置中已有的API Key。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )
    update_desktop_model_settings(
        {
            "mode": "cloud_model",
            "provider": "custom",
            "base_url": "https://saved.example/v1",
            "model": "saved-model",
            "api_key": "saved-key",
            "whisper_model": "",
            "require_ai_narrative": False,
        }
    )
    captured = {}

    def fake_test(gateway) -> str:
        """记录连接测试使用的网关配置。

        参数:
            gateway: 待测试的模型网关。

        返回:
            模拟连接成功说明。
        """
        captured["config"] = gateway._config
        return "测试成功"

    monkeypatch.setattr(
        "video_agent.desktop_settings.OpenAICompatibleModelGateway.test_connection",
        fake_test,
    )

    result = check_desktop_model_settings(
        {
            "mode": "cloud_model",
            "base_url": "https://draft.example/v1",
            "model": "draft-model",
            "api_key": "",
        }
    )

    assert result == {"connected": True, "model": "draft-model", "message": "测试成功"}
    assert captured["config"].api_key == "saved-key"
    assert captured["config"].base_url == "https://draft.example/v1"


def test_complete_requirements_uses_saved_model_configuration(
    tmp_path: Path, monkeypatch
) -> None:
    """验证智能补全使用已保存模型并返回结构化需求。

    参数:
        tmp_path: pytest提供的临时目录。
        monkeypatch: pytest提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )
    update_desktop_model_settings(
        {
            "mode": "cloud_model",
            "provider": "custom",
            "base_url": "https://saved.example/v1",
            "model": "saved-model",
            "api_key": "saved-key",
            "whisper_model": "small",
            "require_ai_narrative": False,
        }
    )
    captured = {}

    def fake_complete(gateway, requirement, theme, target_duration_ms, narrative) -> dict:
        """记录智能补全使用的模型和业务参数。

        参数:
            gateway: 待调用的模型网关。
            requirement: 用户需求。
            theme: 当前主题。
            target_duration_ms: 当前目标时长。
            narrative: 当前叙事方式。

        返回:
            固定结构化补全结果。
        """
        captured.update(
            config=gateway._config,
            values=(requirement, theme, target_duration_ms, narrative),
        )
        return {
            "requirement": "补全后的需求",
            "theme": "团队成长",
            "target_duration_ms": 30000,
            "narrative": "观点递进",
            "constraints": ["完整句优先"],
        }

    monkeypatch.setattr(
        "video_agent.desktop_settings.OpenAICompatibleModelGateway.complete_requirements",
        fake_complete,
    )

    result = complete_desktop_requirements("招聘视频", "招聘", 20000, "故事叙述")

    assert result["theme"] == "团队成长"
    assert result["model_call"]["status"] == "succeeded"
    assert (
        SQLiteRecordStore(tmp_path / "local" / "SuperAgent" / "data").read(
            "model_calls", result["model_call"]["id"]
        )
        == result["model_call"]
    )
    assert captured["values"] == ("招聘视频", "招聘", 20000, "故事叙述")
    assert captured["config"].api_key == "saved-key"


def test_parse_generation_requirement_uses_saved_model_configuration(
    tmp_path: Path, monkeypatch
) -> None:
    """验证生成需求解析使用已保存模型并记录脱敏调用。

    参数:
        tmp_path: pytest提供的临时目录。
        monkeypatch: pytest提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )
    update_desktop_model_settings(
        {
            "mode": "cloud_model",
            "provider": "custom",
            "base_url": "https://saved.example/v1",
            "model": "saved-model",
            "api_key": "saved-key",
            "whisper_model": "small",
            "require_ai_narrative": True,
        }
    )
    captured = {}

    def fake_parse(gateway, requirement, defaults) -> dict:
        """记录需求解析使用的模型、原始需求和快捷设置。

        参数:
            gateway: 待调用的模型网关。
            requirement: 用户原始生成需求。
            defaults: 界面提供的结构化默认值。

        返回:
            固定结构化解析结果。
        """
        captured.update(config=gateway._config, requirement=requirement, defaults=defaults)
        return {
            "requirement": requirement,
            "theme": "招聘",
            "target_duration_ms": 30000,
            "narrative": "痛点—价值",
            "audience": "求职者",
            "key_points": ["岗位价值"],
            "constraints": ["完整句优先"],
            "exclusions": [],
            "assumptions": [],
        }

    monkeypatch.setattr(
        "video_agent.desktop_settings.OpenAICompatibleModelGateway.parse_generation_requirement",
        fake_parse,
    )

    result = parse_desktop_generation_requirement(
        "剪一个招聘视频", "招聘", 20000, "故事叙述"
    )

    assert result["narrative"] == "痛点—价值"
    assert result["model_call"]["operation"] == "generation_requirement_parsing"
    assert captured["defaults"]["target_duration_ms"] == 20000
    assert captured["config"].api_key == "saved-key"


def test_parse_edit_revision_uses_saved_model_configuration(
    tmp_path: Path, monkeypatch
) -> None:
    """验证成片自然语言修改使用已保存模型并返回受控操作。

    参数:
        tmp_path: pytest提供的临时目录。
        monkeypatch: pytest提供的运行时替换工具。
    """
    _write_offline_config(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "video_agent.desktop_settings.apply_desktop_environment", _keep_environment
    )
    update_desktop_model_settings(
        {
            "mode": "cloud_model",
            "provider": "custom",
            "base_url": "https://saved.example/v1",
            "model": "saved-model",
            "api_key": "saved-key",
            "whisper_model": "small",
            "require_ai_narrative": True,
        }
    )

    def fake_parse(gateway, instruction, clips, current) -> dict:
        """返回固定删除操作并校验传入的修订上下文。

        参数:
            gateway: 待调用的模型网关。
            instruction: 用户修改指令。
            clips: 当前可信片段摘要。
            current: 当前成片设置。

        返回:
            固定局部修订结果。
        """
        assert gateway._config.api_key == "saved-key"
        assert instruction == "删掉第二段"
        assert clips[0]["clip_id"] == "clip-2"
        assert current["narrative"] == "故事叙述"
        return {
            "action": "revise",
            "summary": "删除第二段",
            "operations": [{"operation": "delete", "clip_id": "clip-2"}],
            "revised_requirement": None,
            "target_duration_ms": None,
            "narrative": None,
            "requires_confirmation": False,
        }

    monkeypatch.setattr(
        "video_agent.desktop_settings.OpenAICompatibleModelGateway.parse_edit_revision",
        fake_parse,
    )

    result = parse_desktop_edit_revision(
        "删掉第二段",
        [{"clip_id": "clip-2"}],
        {"requirement": "招聘视频", "narrative": "故事叙述"},
    )

    assert result["action"] == "revise"
    assert result["model_call"]["operation"] == "edit_revision_parsing"


@pytest.mark.parametrize(
    "settings",
    [
        {"mode": "cloud_model", "provider": "custom", "base_url": "", "model": "m"},
        {
            "mode": "local_model",
            "provider": "custom",
            "base_url": "file:///model",
            "model": "m",
        },
    ],
)
def test_update_model_settings_rejects_invalid_connection(
    tmp_path: Path, monkeypatch, settings: dict
) -> None:
    """验证不完整或非HTTP模型连接不会写入配置。

    参数:
        tmp_path: pytest 提供的临时目录。
        monkeypatch: pytest 提供的运行时替换工具。
        settings: 待提交的非法模型设置。
    """
    _write_offline_config(tmp_path, monkeypatch)

    with pytest.raises(ValueError):
        update_desktop_model_settings(
            {
                **settings,
                "whisper_model": "",
                "require_ai_narrative": False,
            }
        )
