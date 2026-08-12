from __future__ import annotations

import re
from hashlib import sha256
from itertools import pairwise

from pydantic import BaseModel, ConfigDict, Field, model_validator

from video_agent.analysis.interfaces import TranscriptSpan

_TERMINAL_PATTERN = re.compile(r"[。！？!?…][”’》】）)]*$")
_LEADING_DEPENDENCIES = (
    "但是",
    "但",
    "所以",
    "因此",
    "这个",
    "那个",
    "刚才",
    "然后",
    "不过",
    "而且",
    "其次",
    "最后",
)


class SpeechSentence(BaseModel):
    """描述不可被剪辑边界截断的原素材口播句子。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    leading_context_dependency: bool = False
    terminal_punctuation: bool = False

    @model_validator(mode="after")
    def validate_time_range(self) -> SpeechSentence:
        """校验口播句子的原素材时间范围。

        返回:
            时间范围合法的当前口播句子。

        异常:
            ValueError: 结束时间不晚于开始时间时抛出。
        """
        if self.end_ms <= self.start_ms:
            raise ValueError("口播句子结束时间必须晚于开始时间")
        return self

    @property
    def duration_ms(self) -> int:
        """计算口播句子的原素材时长。

        返回:
            句子时长，单位毫秒。
        """
        return self.end_ms - self.start_ms


class SpeechPassage(BaseModel):
    """描述由一个或多个完整相邻句子组成的候选口播段落。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    sentence_ids: tuple[str, ...] = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(min_length=1)
    leading_context_dependency: bool = False
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def validate_time_range(self) -> SpeechPassage:
        """校验候选段落的原素材时间范围。

        返回:
            时间范围合法的当前候选段落。

        异常:
            ValueError: 结束时间不晚于开始时间时抛出。
        """
        if self.end_ms <= self.start_ms:
            raise ValueError("候选段落结束时间必须晚于开始时间")
        return self

    @property
    def duration_ms(self) -> int:
        """计算候选段落的原素材时长。

        返回:
            候选段落时长，单位毫秒。
        """
        return self.end_ms - self.start_ms


def normalize_speech_text(text: str) -> str:
    """规范化转录文字中的空白且不改写原意。

    参数:
        text: ASR 返回的原始转录文字。

    返回:
        去除首尾空白并压缩内部空白后的文字。

    异常:
        ValueError: 规范化后文字为空时抛出。
    """
    normalized = re.sub(r"\s+", "", text.strip())
    if not normalized:
        raise ValueError("转录文字不能为空")
    return normalized


def _stable_id(prefix: str, *parts: object) -> str:
    """根据可信业务字段生成稳定 ID。

    参数:
        prefix: 稳定 ID 的类型前缀。
        parts: 参与摘要计算的业务字段。

    返回:
        带类型前缀的稳定 SHA-256 ID。
    """
    payload = "\0".join(str(part) for part in parts).encode("utf-8")
    return f"{prefix}_{sha256(payload).hexdigest()}"


def _ends_sentence(text: str) -> bool:
    """判断转录文字是否具有可信句末标点。

    参数:
        text: 已规范化的转录文字。

    返回:
        文字以中文或英文句末标点结束时返回真。
    """
    return bool(_TERMINAL_PATTERN.search(text))


def _depends_on_previous(text: str) -> bool:
    """判断句首表达是否明显依赖前文。

    参数:
        text: 已规范化的完整句文字。

    返回:
        句子以首版承接词表中的表达开头时返回真。
    """
    stripped = text.lstrip("“‘（([《【")
    return stripped.startswith(_LEADING_DEPENDENCIES)


def build_speech_sentences(
    material_id: str,
    spans: list[TranscriptSpan],
    max_join_gap_ms: int = 700,
) -> list[SpeechSentence]:
    """从单素材转录跨度构建不可截断的口播句子。

    参数:
        material_id: 转录所属可信素材 ID。
        spans: 按原素材时间标记的标准化转录跨度。
        max_join_gap_ms: 未完结相邻跨度允许合并的最大静音间隔，单位毫秒。

    返回:
        按原素材时间排列的完整句保护单元。

    异常:
        ValueError: 素材 ID、间隔阈值、跨度顺序或文字不合法时抛出。
    """
    if not material_id.strip():
        raise ValueError("material_id 不能为空")
    if max_join_gap_ms < 0:
        raise ValueError("max_join_gap_ms 不能小于零")
    ordered = sorted(spans, key=lambda item: (item.start_ms, item.end_ms))
    for previous, current in pairwise(ordered):
        if current.start_ms < previous.end_ms:
            raise ValueError("转录跨度不能重叠")

    sentences: list[SpeechSentence] = []
    group: list[TranscriptSpan] = []

    def flush() -> None:
        """将当前跨度组写成一个受保护句子。"""
        if not group:
            return
        text = "".join(normalize_speech_text(item.text) for item in group)
        confidences = [item.confidence for item in group if item.confidence is not None]
        confidence = min(confidences) if confidences else None
        start_ms, end_ms = group[0].start_ms, group[-1].end_ms
        sentences.append(
            SpeechSentence(
                id=_stable_id("sentence", material_id, start_ms, end_ms, text),
                material_id=material_id,
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                confidence=confidence,
                leading_context_dependency=_depends_on_previous(text),
                terminal_punctuation=_ends_sentence(text),
            )
        )
        group.clear()

    for span in ordered:
        if group and (
            _ends_sentence(normalize_speech_text(group[-1].text))
            or span.start_ms - group[-1].end_ms > max_join_gap_ms
        ):
            flush()
        group.append(span)
        if _ends_sentence(normalize_speech_text(span.text)):
            flush()
    flush()
    return sentences


def build_speech_passages(
    sentences: list[SpeechSentence],
    max_duration_ms: int,
    max_sentence_gap_ms: int = 1000,
) -> list[SpeechPassage]:
    """枚举由同素材相邻完整句组成的候选段落。

    参数:
        sentences: 已完成边界保护的口播句子。
        max_duration_ms: 单个候选段落允许的最大源时间跨度，单位毫秒。
        max_sentence_gap_ms: 同段落相邻句子的最大静音间隔，单位毫秒。

    返回:
        按输入句子起点和候选长度稳定排列的候选段落。

    异常:
        ValueError: 时长、间隔或句子顺序不合法时抛出。
    """
    if max_duration_ms <= 0:
        raise ValueError("max_duration_ms 必须大于零")
    if max_sentence_gap_ms < 0:
        raise ValueError("max_sentence_gap_ms 不能小于零")
    passages: list[SpeechPassage] = []
    for start_index, first in enumerate(sentences):
        group: list[SpeechSentence] = []
        for sentence in sentences[start_index:]:
            if group and (
                sentence.material_id != first.material_id
                or sentence.start_ms < group[-1].end_ms
                or sentence.start_ms - group[-1].end_ms > max_sentence_gap_ms
            ):
                break
            if sentence.end_ms - first.start_ms > max_duration_ms:
                break
            group.append(sentence)
            text = "".join(item.text for item in group)
            confidences = [item.confidence for item in group if item.confidence is not None]
            sentence_ids = tuple(item.id for item in group)
            passages.append(
                SpeechPassage(
                    id=_stable_id("passage", first.material_id, *sentence_ids),
                    material_id=first.material_id,
                    sentence_ids=sentence_ids,
                    start_ms=first.start_ms,
                    end_ms=sentence.end_ms,
                    text=text,
                    leading_context_dependency=first.leading_context_dependency,
                    confidence=min(confidences) if confidences else None,
                )
            )
    return passages


def fit_passages_to_duration(
    passages: list[SpeechPassage], target_duration_ms: int
) -> list[SpeechPassage]:
    """按既定顺序选择不超过目标时长的完整候选段落。

    参数:
        passages: 已确定顺序且互不重叠的候选段落。
        target_duration_ms: 目标成片时长，单位毫秒。

    返回:
        不截断任何候选且累计时长不超过目标的前缀。

    异常:
        ValueError: 目标时长不为正数时抛出。
    """
    if target_duration_ms <= 0:
        raise ValueError("target_duration_ms 必须大于零")
    selected: list[SpeechPassage] = []
    duration_ms = 0
    for passage in passages:
        if duration_ms + passage.duration_ms > target_duration_ms:
            break
        selected.append(passage)
        duration_ms += passage.duration_ms
    return selected
