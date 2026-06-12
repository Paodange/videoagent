from __future__ import annotations

import os
from pathlib import Path

import pytest

from video_agent.adapters.jianying import prepare_import_package, run_jianying_import_task

from conftest import FixedMaterialCase


def _confirm_explicit_project(expected: str) -> bool:
    """确认自动化目标与用户显式授权的测试草稿一致。

    参数:
        expected: 剪映任务要求确认的目标草稿名称。

    返回:
        目标草稿名称与环境变量中的显式授权一致时返回 True。
    """
    return expected == os.environ.get("VIDEO_AGENT_JIANYING_E2E_PROJECT", "").strip()


@pytest.mark.jianying_ui
@pytest.mark.skipif(
    os.environ.get("VIDEO_AGENT_RUN_JIANYING_UI_E2E") != "1",
    reason="必须显式设置 VIDEO_AGENT_RUN_JIANYING_UI_E2E=1 才会操作剪映桌面",
)
def test_fixed_material_can_be_assembled_in_jianying(
    tmp_path: Path, fixed_material_case: FixedMaterialCase
) -> None:
    """在显式授权后验证固定素材能够通过 UI 自动化组装到目标剪映草稿。

    参数:
        tmp_path: pytest 提供的临时目录。
        fixed_material_case: 动态生成的固定素材测试案例。

    异常:
        AssertionError: 未提供目标草稿名称或任务未完成时抛出。
    """
    project_name = os.environ.get("VIDEO_AGENT_JIANYING_E2E_PROJECT", "").strip()
    assert project_name, "必须设置 VIDEO_AGENT_JIANYING_E2E_PROJECT 指定允许被清空和覆盖的测试草稿"
    package = prepare_import_package(fixed_material_case.timeline, tmp_path / "jianying-package")

    # 开关和草稿名共同构成显式授权；此测试会清空当前打开草稿的时间线。
    state = run_jianying_import_task(
        package,
        project_name,
        reset=True,
        project_verifier=_confirm_explicit_project,
    )

    assert state["draft_postcondition"]["status"] == "completed"
    assert state.get("completed_at")
