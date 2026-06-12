from __future__ import annotations

import re

from video_agent.editing.selection import _longest_chinese_match, _requirement_terms


def _segment_text(segment: dict, relative_path: str) -> str:
    """汇总片段可用于词法检索的可信文本。

    参数:
        segment: 可信 MaterialSegment 字典。
        relative_path: 片段所属素材的相对路径。

    返回:
        包含转写、视觉摘要、标签和相对路径的归一化文本。
    """
    labels = [
        label.get("name", "") if isinstance(label, dict) else str(label)
        for label in segment.get("labels", [])
    ]
    return " ".join(
        [
            str(segment.get("transcript") or ""),
            str(segment.get("visual_summary") or ""),
            *labels,
            relative_path,
        ]
    ).lower()


def search_segments(
    segments: list[dict], material_relative_paths: dict[str, str], requirement: str
) -> list[dict]:
    """根据可信片段语义文本和素材相对路径执行确定性词法排序。

    参数:
        segments: 待检索的可信 MaterialSegment 字典列表。
        material_relative_paths: 素材 ID 到素材相对路径的映射。
        requirement: 用户的自然语言检索需求。

    返回:
        按匹配分数稳定排序的检索结果，每项包含原片段、分数、原因和命中关键词。
    """
    english, chinese = _requirement_terms(requirement)
    ranked = []
    for index, segment in enumerate(segments):
        text = _segment_text(segment, material_relative_paths.get(segment["material_id"], ""))
        text_words = set(re.findall(r"[a-z0-9]+", text))
        match_scores = {word: 100 for word in english if word in text_words}
        for term in chinese:
            if match := _longest_chinese_match(term, text):
                match_scores[match] = max(match_scores.get(match, 0), 100 * len(match) // len(term))
        matches = list(match_scores)
        ranked.append(
            {
                "segment": segment,
                "score": sum(match_scores.values()),
                "selection_reason": (
                    f"片段内容命中需求关键词：{', '.join(matches)}"
                    if matches
                    else "未命中需求关键词"
                ),
                "matched_keywords": matches,
                "_index": index,
            }
        )

    ranked.sort(key=lambda item: (-item["score"], item["_index"]))
    if not any(item["score"] for item in ranked):
        for item in ranked:
            item["selection_reason"] = "无关键词命中，保持片段原顺序"
    for item in ranked:
        item.pop("_index")
    return ranked
