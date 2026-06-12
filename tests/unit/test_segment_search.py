from video_agent.editing import search_segments


def _segment(segment_id: str, material_id: str, **content: object) -> dict:
    """构造片段检索测试记录。

    参数:
        segment_id: 片段稳定 ID。
        material_id: 所属素材 ID。
        content: 待加入片段的语义内容字段。

    返回:
        可用于检索测试的可信片段字典。
    """
    return {"id": segment_id, "material_id": material_id, **content}


def test_search_segments_ranks_chinese_and_english_across_trusted_fields() -> None:
    """验证中文和英文关键词可跨片段可信字段及相对路径排序。"""
    segments = [
        _segment("city", "m1", transcript="busy city"),
        _segment("sunset", "m2", visual_summary="sunset beach", labels=[{"name": "海边日落"}]),
        _segment("beach", "m3", transcript="walking"),
    ]
    paths = {"m1": "city/night.mp4", "m2": "scenes/view.mp4", "m3": "beach/walk.mp4"}

    results = search_segments(segments, paths, "请制作海边日落 with sunset beach")

    assert [item["segment"]["id"] for item in results] == ["sunset", "beach", "city"]
    assert results[0]["matched_keywords"] == ["sunset", "beach", "海边日落"]
    assert results[0]["score"] == 300


def test_search_segments_keeps_input_order_for_equal_scores_and_missing_paths() -> None:
    """验证同分排序稳定，且缺失素材路径映射不会破坏纯函数检索。"""
    segments = [
        _segment("first", "missing", transcript="sunset"),
        _segment("second", "m2", visual_summary="sunset"),
        _segment("third", "m3"),
    ]

    results = search_segments(segments, {}, "sunset")

    assert [item["segment"]["id"] for item in results] == ["first", "second", "third"]
    assert [item["score"] for item in results] == [100, 100, 0]
    assert segments[0] == {"id": "first", "material_id": "missing", "transcript": "sunset"}


def test_search_segments_keeps_original_order_without_matches() -> None:
    """验证无词法命中时保持原始顺序并提供诚实原因。"""
    segments = [_segment("first", "m1"), _segment("second", "m2")]

    results = search_segments(segments, {"m1": "a.mp4", "m2": "b.mp4"}, "家庭聚会")

    assert [item["segment"]["id"] for item in results] == ["first", "second"]
    assert {item["selection_reason"] for item in results} == {"无关键词命中，保持片段原顺序"}
