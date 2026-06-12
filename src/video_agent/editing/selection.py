from __future__ import annotations

import re
from pathlib import Path


_ENGLISH_STOPWORDS = {
    "a",
    "an",
    "and",
    "create",
    "edit",
    "for",
    "make",
    "please",
    "the",
    "use",
    "video",
    "with",
}
_CHINESE_STOPWORDS = (
    "制作",
    "创建",
    "剪辑",
    "生成",
    "选择",
    "使用",
    "素材",
    "视频",
    "一个",
    "一些",
    "需要",
    "想要",
    "请",
)


def _requirement_terms(requirement: str) -> tuple[list[str], list[str]]:
    """提取用于文本匹配的英文词和中文片段。

    参数:
        requirement: 用户输入的自然语言剪辑需求。

    返回:
        去重后的英文关键词列表和中文关键词片段列表。
    """
    lowered = requirement.lower()
    english = list(
        dict.fromkeys(
            word
            for word in re.findall(r"[a-z0-9]+", lowered)
            if len(word) > 1 and word not in _ENGLISH_STOPWORDS
        )
    )
    chinese_text = lowered
    for stopword in _CHINESE_STOPWORDS:
        chinese_text = chinese_text.replace(stopword, " ")
    chinese = list(dict.fromkeys(re.findall(r"[\u4e00-\u9fff]{2,}", chinese_text)))
    return english, chinese


def _longest_chinese_match(term: str, text: str) -> str | None:
    """查找中文需求片段与素材文本之间最长的连续匹配。

    参数:
        term: 中文需求片段。
        text: 归一化后的素材路径文本。

    返回:
        长度至少为两个汉字的最长匹配；没有匹配时返回空值。
    """
    # 从长到短搜索可让得分和原因保持直观，并避免重叠子串重复加分。
    for length in range(len(term), 1, -1):
        for start in range(len(term) - length + 1):
            candidate = term[start : start + length]
            if candidate in text:
                return candidate
    return None


def select_materials(materials: list[dict], requirement: str) -> list[dict]:
    """根据需求关键词与素材路径文本对素材进行稳定排序。

    参数:
        materials: 待选择的素材记录，每项必须包含 `path`。
        requirement: 用户输入的自然语言剪辑需求。

    返回:
        按匹配分数排序的选择记录；每项包含原素材、分数、原因和命中关键词。

    异常:
        KeyError: 素材记录缺少 `path` 时抛出。
    """
    english, chinese = _requirement_terms(requirement)
    ranked = []
    for index, material in enumerate(materials):
        text = str(Path(material["path"])).lower()
        text_words = set(re.findall(r"[a-z0-9]+", text))
        match_scores = {word: 100 for word in english if word in text_words}
        for term in chinese:
            if match := _longest_chinese_match(term, text):
                match_scores[match] = max(match_scores.get(match, 0), 100 * len(match) // len(term))
        matches = list(match_scores)
        # 使用覆盖比例而非字符数，避免英文长单词天然获得更高分。
        score = sum(match_scores.values())
        ranked.append(
            {
                "material": material,
                "score": score,
                "selection_reason": (
                    f"素材路径命中需求关键词：{', '.join(matches)}"
                    if matches
                    else "未命中需求关键词"
                ),
                "matched_keywords": matches,
                "_index": index,
            }
        )

    if any(item["score"] for item in ranked):
        ranked.sort(key=lambda item: (-item["score"], item["_index"]))
    else:
        for item in ranked:
            item["selection_reason"] = "无关键词命中，保持素材原顺序"
    for item in ranked:
        item.pop("_index")
    return ranked
