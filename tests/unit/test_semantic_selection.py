from __future__ import annotations

import json

from video_agent.editing import select_materials_semantically, select_materials_with_fallback


class _FakeGateway:
    """记录候选上下文并返回固定语义排序。"""

    def __init__(self) -> None:
        """初始化空的请求记录。"""
        self.candidates: list[dict] = []

    def rank_materials(self, requirement: str, candidates: list[dict]) -> list[dict]:
        """返回第二项优先的固定排序。

        参数:
            requirement: 用户剪辑需求。
            candidates: 服务端生成的候选上下文。

        返回:
            固定语义排序结果。
        """
        self.candidates = candidates
        return [
            {"id": "candidate-0002", "score": 90, "reason": "语义匹配"},
            {"id": "candidate-0001", "score": 20, "reason": "次要素材"},
        ]


class _FailingGateway:
    """模拟模型调用失败。"""

    def rank_materials(self, requirement: str, candidates: list[dict]) -> list[dict]:
        """始终模拟模型调用失败。

        参数:
            requirement: 用户剪辑需求。
            candidates: 服务端生成的候选上下文。

        返回:
            此方法始终抛出异常，不会返回。

        异常:
            RuntimeError: 每次调用均抛出。
        """
        raise RuntimeError("模型不可用")


class _UnknownIdGateway:
    """模拟模型返回服务端未提供的候选 ID。"""

    def rank_materials(self, requirement: str, candidates: list[dict]) -> list[dict]:
        """返回未知候选 ID。

        参数:
            requirement: 用户剪辑需求。
            candidates: 服务端生成的候选上下文。

        返回:
            包含未知候选 ID 的排序结果。
        """
        return [{"id": "candidate-9999", "score": 100, "reason": "未知素材"}]


def test_semantic_selection_sends_stable_candidates_and_maps_only_trusted_materials() -> None:
    """验证语义选择传递扩展上下文，并只映射服务端可信素材。"""
    materials = [
        {"path": "trusted-a.mp4", "duration_ms": 1000, "streams": [], "description": "城市"},
        {"path": "trusted-b.mp4", "duration_ms": 2000, "streams": [], "tags": ["日落"]},
    ]
    gateway = _FakeGateway()

    selected = select_materials_semantically(materials, "日落", gateway)

    assert [item["material"] for item in selected] == [materials[1], materials[0]]
    assert [item["candidate_id"] for item in selected] == ["candidate-0002", "candidate-0001"]
    assert gateway.candidates[0] == {
        "id": "candidate-0001",
        "display_name": "trusted-a.mp4",
        "technical_metadata": {"duration_ms": 1000, "streams": []},
        "description": "城市",
    }


def test_semantic_selection_never_serializes_absolute_paths_to_model_candidates() -> None:
    """验证模型候选及嵌套技术元数据不会泄露绝对路径。"""
    materials = [
        {
            "path": r"C:\private\materials\trusted-a.mp4",
            "relative_path": "nested/trusted-a.mp4",
            "keyframe_path": r"C:\private\analysis\frame.jpg",
            "thumbnail_path": "/private/thumb.jpg",
            "metadata": {"path": "/private/source.mov", "codec": "h264"},
            "analysis": {"keyframe_path": "/private/frame.jpg", "summary": "城市"},
        },
        {"path": r"D:\private\trusted-b.mp4"},
    ]
    gateway = _FakeGateway()

    select_materials_semantically(materials, "城市", gateway)

    serialized = json.dumps(gateway.candidates, ensure_ascii=False)
    assert "C:\\\\private" not in serialized
    assert "D:\\\\private" not in serialized
    assert "/private/" not in serialized
    assert gateway.candidates[0]["display_name"] == "nested/trusted-a.mp4"
    assert gateway.candidates[1]["display_name"] == "trusted-b.mp4"
    assert gateway.candidates[0]["technical_metadata"] == {
        "metadata": {"codec": "h264"},
    }


def test_semantic_selection_honestly_falls_back_to_keyword_ranking() -> None:
    """验证模型失败时回退关键词排序并记录真实失败原因。"""
    materials = [{"path": "city.mp4"}, {"path": "海边日落.mp4"}]

    result = select_materials_with_fallback(materials, "制作海边日落视频", _FailingGateway())

    assert result["selection_method"] == "keyword_fallback"
    assert result["fallback_reason"] == "RuntimeError: 模型不可用"
    assert result["selections"][0]["material"] == materials[1]


def test_semantic_selection_honestly_falls_back_for_unknown_candidate_id() -> None:
    """验证模型返回未知候选 ID 时仅回退到可信素材。"""
    materials = [{"path": "city.mp4"}, {"path": "海边日落.mp4"}]

    result = select_materials_with_fallback(materials, "海边日落", _UnknownIdGateway())

    assert result["selection_method"] == "keyword_fallback"
    assert result["fallback_reason"].startswith("KeyError:")
    assert result["selections"][0]["material"] == materials[1]
