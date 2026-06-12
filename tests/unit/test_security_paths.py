from __future__ import annotations

import os
from pathlib import Path

import pytest

from video_agent.security import validate_project_directories


def test_project_directories_require_approved_roots(tmp_path: Path) -> None:
    """验证项目三个目录均必须位于对应预批准根目录内。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    materials_root = tmp_path / "materials"
    output_root = tmp_path / "output"
    materials_root.mkdir()
    output_root.mkdir()

    result = validate_project_directories(
        materials_root / "项目甲",
        output_root / "项目甲",
        materials_root / "历史成片",
        (materials_root,),
        (output_root,),
    )

    assert result == (
        (materials_root / "项目甲").resolve(),
        (output_root / "项目甲").resolve(),
        (materials_root / "历史成片").resolve(),
    )

    with pytest.raises(PermissionError, match="output"):
        validate_project_directories(
            materials_root,
            tmp_path / "越权输出",
            materials_root,
            (materials_root,),
            (output_root,),
        )


def test_empty_roots_are_denied_unless_enforcement_is_disabled(tmp_path: Path) -> None:
    """验证空授权根默认拒绝，同时允许开发调用者显式关闭强制校验。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    with pytest.raises(PermissionError, match="未配置"):
        validate_project_directories(tmp_path, tmp_path, tmp_path, (), ())

    assert validate_project_directories(
        tmp_path, tmp_path, tmp_path, (), (), enforce=False
    ) == (
        tmp_path.resolve(),
        tmp_path.resolve(),
        tmp_path.resolve(),
    )


def test_symlink_escape_is_denied(tmp_path: Path) -> None:
    """验证解析符号链接后会拒绝从授权根目录逃逸。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    link = allowed / "escaped"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("当前环境不允许创建目录符号链接")

    with pytest.raises(PermissionError, match="materials"):
        validate_project_directories(link, allowed, allowed, (allowed,), (allowed,))

    assert os.path.samefile(link.resolve(), outside)
