from __future__ import annotations

from pathlib import Path


def _resolve(path: Path) -> Path:
    """解析目录路径及其已有父目录中的符号链接。

    参数:
        path: 待解析的目录路径。

    返回:
        规范化后的绝对路径。
    """
    return path.resolve(strict=False)


def _require_allowed(path: Path, roots: tuple[Path, ...], label: str) -> None:
    """要求目录位于任一预批准根目录内。

    参数:
        path: 待校验的规范化目录。
        roots: 对应类别的预批准根目录。
        label: 用于错误信息的目录名称。

    异常:
        PermissionError: 未配置授权根目录或目录越权时抛出。
    """
    resolved_roots = tuple(_resolve(root) for root in roots)
    if not resolved_roots:
        raise PermissionError(f"{label}未配置预批准根目录")
    if not any(path == root or path.is_relative_to(root) for root in resolved_roots):
        raise PermissionError(f"{label}超出预批准根目录: {path}")


def validate_project_directories(
    materials_dir: Path,
    output_dir: Path,
    finished_dir: Path,
    allowed_material_roots: tuple[Path, ...],
    allowed_output_roots: tuple[Path, ...],
    *,
    enforce: bool = True,
) -> tuple[Path, Path, Path]:
    """解析并校验项目素材、输出和历史成片目录的授权边界。

    参数:
        materials_dir: 项目素材目录。
        output_dir: 项目输出目录。
        finished_dir: 项目历史成片目录。
        allowed_material_roots: 可读取素材与历史成片的预批准根目录。
        allowed_output_roots: 可写入输出的预批准根目录。
        enforce: 是否强制执行授权边界；试用场景应保持为 True。

    返回:
        解析符号链接后的素材、输出和历史成片目录。

    异常:
        PermissionError: 强制校验时目录未获授权或授权根目录为空时抛出。
    """
    materials = _resolve(materials_dir)
    output = _resolve(output_dir)
    finished = _resolve(finished_dir)
    if enforce:
        _require_allowed(materials, allowed_material_roots, "materials 目录")
        _require_allowed(output, allowed_output_roots, "output 目录")
        _require_allowed(finished, allowed_material_roots, "finished 目录")
    return materials, output, finished
