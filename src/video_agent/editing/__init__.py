"""提供与具体视频编辑器无关的剪辑决策能力。"""

from video_agent.editing.revision import (
    EditRevisionOperation,
    parse_revision_operations,
    revise_video_timeline,
)
from video_agent.editing.segment_search import search_segments
from video_agent.editing.selection import select_materials
from video_agent.editing.semantic_selection import (
    select_materials_semantically,
    select_materials_with_fallback,
)
from video_agent.editing.speech import (
    SpeechPassage,
    SpeechSentence,
    build_speech_passages,
    build_speech_sentences,
    fit_passages_to_duration,
    normalize_speech_text,
)

__all__ = [
    "EditRevisionOperation",
    "SpeechPassage",
    "SpeechSentence",
    "build_speech_passages",
    "build_speech_sentences",
    "fit_passages_to_duration",
    "normalize_speech_text",
    "parse_revision_operations",
    "revise_video_timeline",
    "search_segments",
    "select_materials",
    "select_materials_semantically",
    "select_materials_with_fallback",
]
