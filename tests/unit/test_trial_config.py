from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from video_agent.config import TrialConfig, TrialMode, load_trial_config


def test_missing_config_returns_safe_local_defaults(tmp_path: Path) -> None:
    """验证缺失配置文件返回强制授权且默认关闭外部能力的安全配置。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    config = load_trial_config(tmp_path / "missing.json")

    assert config.mode == TrialMode.OFFLINE
    assert config.allowed_material_roots == ()
    assert config.allowed_output_roots == ()
    assert not config.allow_cloud_model
    assert not config.allow_remote_visual_analysis
    assert not config.diagnostics_screenshots
    assert not config.telemetry


def test_config_loads_explicit_json_and_resolves_chinese_roots(tmp_path: Path) -> None:
    """验证明确 JSON 配置可加载并规范化敏感中文目录。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    materials = tmp_path / "客户甲素材"
    output = tmp_path / "私密输出"
    materials.mkdir()
    output.mkdir()
    path = tmp_path / "trial.json"
    path.write_text(
        json.dumps(
            {
                "mode": "local_model",
                "allowed_material_roots": [str(materials)],
                "allowed_output_roots": [str(output)],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    config = load_trial_config(path)

    assert config.allowed_material_roots == (materials.resolve(),)
    assert config.allowed_output_roots == (output.resolve(),)


@pytest.mark.parametrize(
    "data",
    [
        {"api_key": "sk-do-not-save-this"},
        {"unknown": True},
        {"mode": "cloud_model"},
        {"allow_remote_visual_analysis": True},
        {"allowed_material_roots": ["relative"]},
    ],
)
def test_config_rejects_extra_fields_unsafe_permissions_and_invalid_roots(
    data: dict,
) -> None:
    """验证严格配置拒绝明文密钥、额外字段、未授权云能力和无效目录。

    参数:
        data: 待验证的无效配置。
    """
    with pytest.raises(ValidationError):
        TrialConfig.model_validate(data)
