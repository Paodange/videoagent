from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path


ANALYSIS_CACHE_SCHEMA_VERSION = 1
_HASH_CHUNK_BYTES = 1024 * 1024


def hash_file_sha256(path: Path) -> str:
    """流式计算文件完整内容的 SHA-256 指纹。

    参数:
        path: 待读取的素材文件路径。

    返回:
        64 位小写十六进制 SHA-256 指纹。

    异常:
        OSError: 素材文件无法完整读取时抛出。
    """
    digest = sha256()
    with path.open("rb") as source:
        while chunk := source.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def build_analysis_signature(settings: dict[str, object]) -> str:
    """根据分析算法版本和有效配置生成稳定签名。

    参数:
        settings: 不含密钥、路径等项目私有信息的有效分析配置。

    返回:
        64 位小写十六进制配置签名。

    异常:
        TypeError: 配置包含不可 JSON 序列化的值时抛出。
    """
    payload = {
        "schema_version": ANALYSIS_CACHE_SCHEMA_VERSION,
        "settings": settings,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def build_analysis_cache_id(content_sha256: str, analysis_signature: str) -> str:
    """组合内容指纹与分析签名生成跨项目缓存 ID。

    参数:
        content_sha256: 素材完整内容 SHA-256 指纹。
        analysis_signature: 当前有效分析配置签名。

    返回:
        带固定前缀的稳定缓存 ID。
    """
    digest = sha256(
        f"{content_sha256}\0{analysis_signature}".encode("ascii")
    ).hexdigest()
    return f"analysis_cache_{digest}"
