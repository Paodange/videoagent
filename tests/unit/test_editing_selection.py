from video_agent.editing import select_materials


def test_select_materials_ranks_chinese_and_english_matches_stably() -> None:
    """验证中英文关键词命中按分数排序，并以原始顺序处理同分。"""
    materials = [
        {"path": "C:/素材/city/night.mp4"},
        {"path": "C:/素材/海边日落.mp4"},
        {"path": "C:/素材/sunset-beach.mp4"},
        {"path": "C:/素材/海边散步.mp4"},
    ]

    selected = select_materials(materials, "请制作海边日落 video with sunset")

    assert [item["material"]["path"] for item in selected] == [
        "C:/素材/海边日落.mp4",
        "C:/素材/sunset-beach.mp4",
        "C:/素材/海边散步.mp4",
        "C:/素材/city/night.mp4",
    ]
    assert selected[0]["score"] == 100
    assert selected[0]["matched_keywords"] == ["海边日落"]
    assert selected[1]["matched_keywords"] == ["sunset"]
    assert "命中需求关键词" in selected[0]["selection_reason"]


def test_select_materials_keeps_original_order_without_matches() -> None:
    """验证没有关键词命中时保持素材原始顺序并记录可解释原因。"""
    materials = [{"path": "b.mp4"}, {"path": "a.mp4"}]

    selected = select_materials(materials, "制作一个温馨家庭视频")

    assert [item["material"] for item in selected] == materials
    assert {item["score"] for item in selected} == {0}
    assert {item["selection_reason"] for item in selected} == {"无关键词命中，保持素材原顺序"}


def test_select_materials_scores_partial_chinese_match() -> None:
    """验证中文需求片段部分命中时记录覆盖比例分数。"""
    materials = [{"path": "C:/素材/家庭聚会.mp4"}, {"path": "C:/素材/城市夜景.mp4"}]

    selected = select_materials(materials, "制作温馨家庭视频")

    assert selected[0]["matched_keywords"] == ["家庭"]
    assert selected[0]["score"] == 50
    assert selected[1]["score"] == 0


def test_select_materials_keeps_original_order_for_empty_requirement() -> None:
    """验证空需求不会虚构匹配结果或改变素材顺序。"""
    materials = [{"path": "b.mp4"}, {"path": "a.mp4"}]

    selected = select_materials(materials, "")

    assert [item["material"] for item in selected] == materials
    assert {item["selection_reason"] for item in selected} == {"无关键词命中，保持素材原顺序"}
