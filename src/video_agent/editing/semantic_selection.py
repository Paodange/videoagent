from __future__ import annotations

from pathlib import PurePath, PurePosixPath, PureWindowsPath
from typing import Any, Protocol

from video_agent.editing.selection import select_materials


_OPTIONAL_SEMANTIC_FIELDS = ("analysis", "description", "tags", "transcript")


def _is_path_field(name: object) -> bool:
    """判断字段名是否表示路径数据。

    参数:
        name: 待检查的字段名。

    返回:
        字段名为 `path` 或以 `_path`、`_paths` 结尾时返回真。
    """
    lowered = str(name).lower()
    return lowered == "path" or lowered.endswith(("_path", "_paths"))


def _is_absolute_path(value: str) -> bool:
    """判断字符串是否表示 Windows 或 POSIX 绝对路径。

    参数:
        value: 待检查的字符串。

    返回:
        字符串表示任一平台绝对路径时返回真。
    """
    return PureWindowsPath(value).is_absolute() or PurePosixPath(value).is_absolute()


def _sanitize_candidate_value(value: Any) -> Any:
    """递归清理模型候选上下文中的路径字段和绝对路径值。

    参数:
        value: 待清理的候选上下文值。

    返回:
        不含路径字段和绝对路径暴露的候选上下文值。
    """
    if isinstance(value, dict):
        return {
            key: _sanitize_candidate_value(item)
            for key, item in value.items()
            if not _is_path_field(key)
        }
    if isinstance(value, list):
        return [_sanitize_candidate_value(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_candidate_value(item) for item in value]
    if isinstance(value, str) and _is_absolute_path(value):
        # 非路径字段中的意外绝对路径只保留文件名，避免嵌套分析结果泄露本机目录。
        return PurePath(value.replace("\\", "/")).name
    return value


def _display_name(material: dict) -> str:
    """生成可安全发送给模型的素材显示名称。

    参数:
        material: 可信素材记录。

    返回:
        素材相对路径；不存在时返回绝对或相对素材路径的文件名。

    异常:
        KeyError: 素材同时缺少 `relative_path` 和 `path` 时抛出。
    """
    if relative_path := material.get("relative_path"):
        value = str(relative_path)
        return PurePath(value.replace("\\", "/")).name if _is_absolute_path(value) else value
    return PurePath(str(material["path"]).replace("\\", "/")).name


class MaterialRankingGateway(Protocol):
    """定义语义选材所需的最小模型网关能力。"""

    def rank_materials(self, requirement: str, candidates: list[dict[str, Any]]) -> list[dict]:
        """对全部候选素材进行语义排序。

        参数:
            requirement: 用户的自然语言剪辑需求。
            candidates: 含稳定候选 ID 和素材上下文的候选列表。

        返回:
            按相关性排序且包含 ID、分数和理由的结果。
        """
        ...


def select_materials_semantically(
    materials: list[dict], requirement: str, gateway: MaterialRankingGateway
) -> list[dict]:
    """通过模型语义排序素材，并仅映射服务端原始素材记录。

    参数:
        materials: 待排序的可信素材记录。
        requirement: 用户的自然语言剪辑需求。
        gateway: 执行严格结构化排序的模型网关。

    返回:
        按模型结果排序的选择记录。

    异常:
        KeyError: 素材缺少路径时抛出。
        ModelGatewayError: 模型调用或排序结果校验失败时由网关抛出。
    """
    candidates, material_by_id = [], {}
    for index, material in enumerate(materials, start=1):
        candidate_id = f"candidate-{index:04d}"
        candidate = {
            "id": candidate_id,
            "display_name": _display_name(material),
            "technical_metadata": _sanitize_candidate_value(
                {
                    key: value
                    for key, value in material.items()
                    if not _is_path_field(key) and key not in _OPTIONAL_SEMANTIC_FIELDS
                }
            ),
        }
        for field in _OPTIONAL_SEMANTIC_FIELDS:
            if field in material:
                candidate[field] = _sanitize_candidate_value(material[field])
        candidates.append(candidate)
        material_by_id[candidate_id] = material

    rankings = gateway.rank_materials(requirement, candidates)
    return [
        {
            "material": material_by_id[item["id"]],
            "candidate_id": item["id"],
            "score": item["score"],
            "selection_reason": item["reason"],
            "matched_keywords": [],
        }
        for item in rankings
    ]


def select_materials_with_fallback(
    materials: list[dict],
    requirement: str,
    gateway: MaterialRankingGateway | None,
) -> dict:
    """优先使用模型语义排序，并在不可用或失败时诚实回退关键词排序。

    参数:
        materials: 待排序的可信素材记录。
        requirement: 用户的自然语言剪辑需求。
        gateway: 已配置的模型网关；未配置时为空。

    返回:
        包含选择方法、回退原因和排序结果的字典。
    """
    if gateway is not None:
        try:
            return {
                "selection_method": "model_semantic",
                "fallback_reason": None,
                "selections": select_materials_semantically(materials, requirement, gateway),
            }
        except Exception as error:
            fallback_reason = f"{type(error).__name__}: {error}"
    else:
        fallback_reason = "模型网关未配置"
    return {
        "selection_method": "keyword_fallback",
        "fallback_reason": fallback_reason,
        "selections": select_materials(materials, requirement),
    }
