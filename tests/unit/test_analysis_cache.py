from pathlib import Path

from video_agent.analysis import (
    build_analysis_cache_id,
    build_analysis_signature,
    hash_file_sha256,
)


def test_file_hash_depends_on_full_content_not_path(tmp_path: Path) -> None:
    """验证完整内容相同的不同路径具有相同 SHA-256 指纹。

    参数:
        tmp_path: pytest 提供的临时目录。
    """
    first = tmp_path / "first.mp4"
    second = tmp_path / "nested" / "second.mp4"
    second.parent.mkdir()
    first.write_bytes(b"prefix" + b"payload" * 200000)
    second.write_bytes(first.read_bytes())

    assert hash_file_sha256(first) == hash_file_sha256(second)


def test_analysis_signature_is_stable_and_configuration_sensitive() -> None:
    """验证配置签名不受字典顺序影响且会响应有效配置变化。"""
    first = build_analysis_signature(
        {"transcription": {"enabled": True, "model": "small"}, "vision": False}
    )
    reordered = build_analysis_signature(
        {"vision": False, "transcription": {"model": "small", "enabled": True}}
    )
    changed = build_analysis_signature(
        {"transcription": {"enabled": True, "model": "medium"}, "vision": False}
    )

    assert first == reordered
    assert first != changed
    assert build_analysis_cache_id("a" * 64, first).startswith("analysis_cache_")
