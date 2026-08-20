from __future__ import annotations

import pytest

from video_agent.analysis.interfaces import TranscriptSpan
from video_agent.editing import (
    SpeechPassage,
    build_speech_passages,
    build_speech_sentences,
    fit_passages_to_duration,
)


def _span(start_ms: int, end_ms: int, text: str) -> TranscriptSpan:
    """创建测试用转录跨度。

    参数:
        start_ms: 原素材开始时间，单位毫秒。
        end_ms: 原素材结束时间，单位毫秒。
        text: 转录文字。

    返回:
        测试用标准化转录跨度。
    """
    return TranscriptSpan(start_ms=start_ms, end_ms=end_ms, text=text)


def test_build_sentences_merges_adjacent_incomplete_spans() -> None:
    """验证相邻未完结跨度合并为一个受保护完整句。"""
    sentences = build_speech_sentences(
        "material-1",
        [_span(0, 800, "今天我们来聊"), _span(900, 1800, "怎样把口播剪得更自然。")],
    )

    assert len(sentences) == 1
    assert sentences[0].text == "今天我们来聊怎样把口播剪得更自然。"
    assert (sentences[0].start_ms, sentences[0].end_ms) == (0, 1800)
    assert sentences[0].terminal_punctuation is True


def test_build_sentences_keeps_multi_sentence_span_indivisible() -> None:
    """验证没有字级时间戳时不按字符拆分同一 ASR 跨度。"""
    sentences = build_speech_sentences(
        "material-1",
        [_span(0, 2200, "第一句已经说完。第二句也在同一跨度。")],
    )

    assert len(sentences) == 1
    assert sentences[0].text == "第一句已经说完。第二句也在同一跨度。"
    assert sentences[0].duration_ms == 2200


def test_build_sentences_marks_leading_context_dependency() -> None:
    """验证转折或承接表达开头的句子被标记为依赖上文。"""
    sentences = build_speech_sentences(
        "material-1",
        [_span(0, 1000, "这是核心观点。"), _span(1200, 2300, "但是还要考虑素材质量。")],
    )

    assert sentences[0].leading_context_dependency is False
    assert sentences[1].leading_context_dependency is True


def test_build_sentences_rejects_overlapping_spans() -> None:
    """验证重叠转录跨度不能进入完整句构建。

    异常:
        ValueError: 输入转录跨度重叠时抛出。
    """
    with pytest.raises(ValueError, match="重叠"):
        build_speech_sentences(
            "material-1",
            [_span(0, 1000, "第一句。"), _span(900, 1500, "第二句。")],
        )


def test_build_passages_never_uses_partial_sentence() -> None:
    """验证自然段候选只组合完整句且不跨越最大时长。"""
    sentences = build_speech_sentences(
        "material-1",
        [
            _span(0, 1000, "第一句。"),
            _span(1100, 2100, "第二句。"),
            _span(2200, 4200, "第三句比较长。"),
        ],
    )

    passages = build_speech_passages(sentences, max_duration_ms=2500)

    assert [(item.start_ms, item.end_ms) for item in passages] == [
        (0, 1000),
        (0, 2100),
        (1100, 2100),
        (2200, 4200),
    ]
    assert all(item.text in {"第一句。", "第一句。第二句。", "第二句。", "第三句比较长。"} for item in passages)


def test_build_passages_does_not_cross_materials() -> None:
    """验证候选自然段不能跨越不同素材。"""
    sentences = [
        *build_speech_sentences("material-1", [_span(0, 1000, "第一条。")]),
        *build_speech_sentences("material-2", [_span(0, 1000, "第二条。")]),
    ]

    passages = build_speech_passages(sentences, max_duration_ms=3000)

    assert len(passages) == 2
    assert {item.material_id for item in passages} == {"material-1", "material-2"}


def test_fit_duration_keeps_whole_passages() -> None:
    """验证目标时长落在句中时只取完整候选，不截短最后一句。"""
    passages = [
        SpeechPassage(
            id="passage-1",
            material_id="material-1",
            sentence_ids=("sentence-1",),
            start_ms=0,
            end_ms=1800,
            text="第一句。",
        ),
        SpeechPassage(
            id="passage-2",
            material_id="material-1",
            sentence_ids=("sentence-2",),
            start_ms=1900,
            end_ms=3900,
            text="第二句。",
        ),
    ]

    selected = fit_passages_to_duration(passages, target_duration_ms=3000)

    assert [item.id for item in selected] == ["passage-1"]
