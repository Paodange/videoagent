from __future__ import annotations

import os
import shutil
from contextlib import contextmanager
from contextvars import ContextVar
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from ipaddress import ip_address
from pathlib import Path
from threading import RLock
from time import monotonic
from typing import Callable, Iterator
from urllib.parse import urlsplit
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from video_agent.adapters.ffmpeg.keyframes import extract_keyframe
from video_agent.adapters.ffmpeg.preview import render_preview
from video_agent.adapters.models import (
    FasterWhisperConfig,
    FasterWhisperTranscriber,
    OpenAICompatibleVisualAnalyzer,
    VisualAnalyzerConfig,
)
from video_agent.analysis import (
    AnalysisCapability,
    AnalysisCapabilityState,
    AnalysisReport,
    CapabilityStatus,
    MaterialAnalysis,
    MaterialAnalysisStatus,
    MaterialSegment,
    build_analysis_cache_id,
    build_analysis_signature,
    detect_video_segments,
    hash_file_sha256,
    sample_keyframe_positions,
    stable_segment_id,
)
from video_agent.analysis.finished import (
    build_finished_video_metrics,
    stable_finished_video_id,
)
from video_agent.analysis.interfaces import (
    CapabilityUnavailableError,
    Transcriber,
    TranscriptSpan,
    VisualAnalyzer,
)
from video_agent.config import TrialConfig, TrialMode, load_trial_config
from video_agent.editing import (
    LogicalEditPlan,
    NarrativeRole,
    NarrativeSlot,
    SpeechPassage,
    build_deterministic_narrative_plan,
    build_speech_passages,
    build_speech_sentences,
    deduplicate_passages,
    parse_revision_operations,
    revise_video_timeline,
    search_segments,
    select_materials_with_fallback,
    validate_passage_sequence,
    validate_source_diversity,
)
from video_agent.mcp.jianying_tools import edit_export_jianying
from video_agent.media.probe import probe_media
from video_agent.models import ModelGatewayConfig, OpenAICompatibleModelGateway
from video_agent.projects import FinishedVideoReport
from video_agent.runtime import apply_desktop_environment
from video_agent.security import REDACTED, redact, validate_project_directories
from video_agent.storage import SQLiteRecordStore
from video_agent.styles import (
    FinishedVideoMetrics,
    StyleDimension,
    StyleProfileVersion,
    apply_style_profile,
    learn_style_profile,
    revise_style_profile,
)
from video_agent.timeline import Canvas, Clip, Timeline, Track, TrackType

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi"}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | {".mp3", ".wav", ".m4a", ".jpg", ".jpeg", ".png"}
mcp = FastMCP("Video Agent", json_response=True)
_AGENT_PROGRESS: ContextVar[Callable[[dict], None] | None] = ContextVar(
    "video_agent_progress", default=None
)


@contextmanager
def agent_progress_scope(callback: Callable[[dict], None]) -> Iterator[None]:
    """在当前桌面桥接调用范围内安装Agent进度接收函数。

    参数:
        callback: 接收阶段、标题和安全说明字典的同步函数。

    返回:
        进入后可由叙事领域代码发送进度、退出时恢复原上下文的上下文管理器。
    """
    token = _AGENT_PROGRESS.set(callback)
    try:
        yield
    finally:
        _AGENT_PROGRESS.reset(token)


def _emit_agent_progress(phase: str, title: str, detail: str) -> None:
    """向当前桌面调用发送不包含私密推理的Agent进度。

    参数:
        phase: 当前工作阶段标识。
        title: 用户可读的短标题。
        detail: 候选数量、校验动作或模型接收进度等安全说明。
    """
    callback = _AGENT_PROGRESS.get()
    if callback is not None:
        callback({"phase": phase, "title": title, "detail": detail})
_STATE_LOCK = RLock()
_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="video-agent")
_RECOVERED_DATA_DIRS: set[Path] = set()
_TRANSCRIPT_END_CLAMP_MS = 500
_TRANSCRIPT_TAIL_DISCARD_MS = 3000


def _trial_config() -> tuple[TrialConfig, bool]:
    """读取 MCP Server 当前试用配置和强制执行状态。

    返回:
        试用配置，以及是否因显式设置环境变量而强制执行配置。

    异常:
        OSError: 显式配置文件存在但无法读取时抛出。
        json.JSONDecodeError: 显式配置文件不是合法 JSON 时抛出。
        pydantic.ValidationError: 显式配置内容不符合严格 Schema 时抛出。
    """
    path = os.environ.get("VIDEO_AGENT_TRIAL_CONFIG", "").strip()
    if not path:
        return TrialConfig(), False
    return load_trial_config(Path(path)), True


def _safe_error_message(error: Exception) -> str:
    """生成不包含环境变量 API key 的可持久化错误消息。

    参数:
        error: 待转换为安全文本的异常。

    返回:
        已移除已知模型凭据并经过通用脱敏的错误消息。
    """
    message = str(error)
    for name in ("VIDEO_AGENT_MODEL_API_KEY", "VIDEO_AGENT_VISION_API_KEY"):
        if secret := os.environ.get(name):
            message = message.replace(secret, REDACTED)
    return str(redact(message))


def _is_local_gateway_url(base_url: str) -> bool:
    """使用结构化 URL 解析判断模型网关是否指向本机。

    参数:
        base_url: 待判断的模型网关基础 URL。

    返回:
        URL 使用 HTTP(S) 且主机为 localhost 或回环 IP 时返回真。
    """
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.hostname.lower() == "localhost":
        return True
    try:
        return ip_address(parsed.hostname).is_loopback
    except ValueError:
        return False


def _is_supported_gateway_url(base_url: str) -> bool:
    """判断模型网关 URL 是否为无内嵌凭据的 HTTP(S) 地址。

    参数:
        base_url: 待判断的模型网关基础 URL。

    返回:
        URL 结构有效、使用 HTTP(S) 且未内嵌凭据时返回真。
    """
    try:
        parsed = urlsplit(base_url)
        return (
            parsed.scheme in {"http", "https"}
            and parsed.hostname is not None
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def _model_gateway_denial(base_url: str) -> str | None:
    """按 TrialConfig 判断文本模型网关是否应被拒绝。

    参数:
        base_url: 待连接的文本模型网关基础 URL。

    返回:
        允许创建网关时返回空值，否则返回可持久化的拒绝原因。
    """
    config, enforce = _trial_config()
    if not enforce:
        return None
    if not _is_supported_gateway_url(base_url):
        return "TrialConfig 拒绝无效或内嵌凭据的模型网关 URL"
    if config.mode == TrialMode.OFFLINE:
        return "TrialConfig offline 模式禁止使用模型网关"
    if config.mode == TrialMode.LOCAL_MODEL and not _is_local_gateway_url(base_url):
        return "TrialConfig local_model 模式仅允许 localhost 或回环 IP 模型网关"
    if config.mode == TrialMode.CLOUD_MODEL and not config.allow_cloud_model:
        return "TrialConfig 未授权云模型"
    return None


def _create_model_gateway() -> tuple[OpenAICompatibleModelGateway | None, str | None]:
    """按环境配置和 TrialConfig 许可创建文本模型网关。

    返回:
        已授权且配置完整时返回模型网关和空原因，否则返回空网关和回退原因。

    异常:
        ValueError: 模型环境配置或显式 TrialConfig 不合法时抛出。
    """
    config = ModelGatewayConfig.from_env()
    if config is None:
        return None, "模型网关未配置"
    if denial := _model_gateway_denial(config.base_url):
        return None, denial
    return OpenAICompatibleModelGateway(config), None


def _visual_gateway_denial(project: dict) -> str | None:
    """按项目授权与 TrialConfig 判断视觉模型网关是否应被拒绝。

    参数:
        project: 已通过授权完整性校验的项目记录。

    返回:
        允许创建视觉分析器或视觉网关未配置时返回空值，否则返回拒绝原因。
    """
    visual_config = VisualAnalyzerConfig.from_env()
    if visual_config is None:
        return None
    config, enforce = _trial_config()
    if not enforce:
        return None
    if not _is_supported_gateway_url(visual_config.base_url):
        return "TrialConfig 拒绝无效或内嵌凭据的视觉网关 URL"
    if config.mode == TrialMode.OFFLINE:
        return "TrialConfig offline 模式禁止使用视觉模型网关"
    if config.mode == TrialMode.LOCAL_MODEL:
        if _is_local_gateway_url(visual_config.base_url):
            return None
        return "TrialConfig local_model 模式仅允许 localhost 或回环 IP 视觉网关"
    if not config.allow_cloud_model:
        return "TrialConfig 未授权云模型"
    if _is_local_gateway_url(visual_config.base_url):
        return None
    if not config.allow_remote_visual_analysis:
        return "TrialConfig 未授权远程视觉分析"
    if not project.get("allow_remote_visual_analysis", False):
        return "项目未授权远程视觉分析"
    return None


def _create_project_visual_analyzer(
    project: dict,
) -> tuple[VisualAnalyzer | None, str | None]:
    """按项目授权与 TrialConfig 许可创建视觉分析器。

    参数:
        project: 已通过授权完整性校验的项目记录。

    返回:
        已授权且配置完整时返回视觉分析器和空原因，否则返回空分析器和原因。

    异常:
        ValueError: 视觉环境配置或显式 TrialConfig 不合法时抛出。
    """
    if denial := _visual_gateway_denial(project):
        return None, denial
    analyzer = _create_visual_analyzer()
    return analyzer, None if analyzer is not None else "视觉分析能力未配置"


def _validate_project_directories(
    materials_dir: Path, output_dir: Path, finished_videos_dir: Path | None
) -> tuple[Path, Path, Path | None]:
    """按当前 TrialConfig 解析并校验项目目录。

    参数:
        materials_dir: 项目素材目录。
        output_dir: 项目输出目录。
        finished_videos_dir: 可选历史成片目录。

    返回:
        解析符号链接后的素材、输出和可选历史成片目录。

    异常:
        PermissionError: 显式配置后任一目录未位于预批准根目录时抛出。
        OSError: 显式配置文件无法读取时抛出。
    """
    config, enforce = _trial_config()
    materials, output, finished = validate_project_directories(
        materials_dir,
        output_dir,
        finished_videos_dir or materials_dir,
        config.allowed_material_roots,
        config.allowed_output_roots,
        enforce=enforce,
    )
    return materials, output, finished if finished_videos_dir is not None else None


def _now() -> str:
    """生成当前 UTC 时间字符串。

    返回:
        ISO 8601 格式的 UTC 时间字符串。
    """
    return datetime.now(UTC).isoformat()


def _material_id(project_id: str, relative_path: str) -> str:
    """根据项目和相对路径生成稳定素材 ID。

    参数:
        project_id: 素材所属项目 ID。
        relative_path: 素材相对于授权素材目录的 POSIX 路径。

    返回:
        不读取文件内容的稳定素材 ID。
    """
    digest = sha256(f"{project_id}\0{relative_path}".encode()).hexdigest()
    return f"material_{digest}"


def _analysis_signature(enable_transcription: bool, enable_vision: bool) -> str:
    """生成当前素材分析能力与模型配置的稳定签名。

    参数:
        enable_transcription: 本次是否启用语音转录。
        enable_vision: 本次是否启用视觉分析。

    返回:
        不含凭据的分析配置 SHA-256 签名。
    """
    whisper = FasterWhisperConfig.from_env() if enable_transcription else None
    vision = VisualAnalyzerConfig.from_env() if enable_vision else None
    return build_analysis_signature(
        {
            "segmentation": "scene_detection_v1",
            "keyframe_sampling": "multi_frame_v1",
            "transcription": {
                "enabled": enable_transcription,
                "model": whisper.model_name if whisper else None,
                "device": whisper.device if whisper else None,
                "compute_type": whisper.compute_type if whisper else None,
            },
            "vision": {
                "enabled": enable_vision,
                "base_url": vision.base_url if vision else None,
                "model": vision.model if vision else None,
            },
        }
    )


def _style_pointer_id(project_id: str, profile_id: str) -> str:
    """生成项目内风格画像当前指针的稳定记录 ID。

    参数:
        project_id: 画像所属项目 ID。
        profile_id: 项目内稳定画像 ID。

    返回:
        不包含业务文本和路径字符的稳定记录 ID。
    """
    digest = sha256(f"{project_id}\0{profile_id}".encode()).hexdigest()
    return f"style_profile_{digest}"


def _finished_metrics(project_id: str, content_type: str) -> list[FinishedVideoMetrics]:
    """读取并严格校验项目指定内容类型的历史成片指标。

    参数:
        project_id: 指标所属项目 ID。
        content_type: 待筛选的内容类型。

    返回:
        通过归属和稳定 ID 校验的指标列表。

    异常:
        ValueError: 指标归属、稳定 ID 或内容被篡改，或没有匹配指标时抛出。
    """
    metrics: list[FinishedVideoMetrics] = []
    for stored in _list_records("finished_video_metrics"):
        if stored.get("project_id") != project_id:
            continue
        relative_path = stored.get("relative_path")
        video_id = stored.get("video_id")
        payload = {key: stored.get(key) for key in FinishedVideoMetrics.model_fields}
        try:
            metric = FinishedVideoMetrics.model_validate(payload)
        except Exception as error:
            raise ValueError(f"历史成片指标记录已被篡改: {video_id}") from error
        if (
            stored.get("id") != video_id
            or not isinstance(relative_path, str)
            or stable_finished_video_id(project_id, relative_path) != video_id
        ):
            raise ValueError(f"历史成片指标记录已被篡改: {video_id}")
        if metric.content_type == content_type:
            metrics.append(metric)
    if not metrics:
        raise ValueError("没有目标内容类型的历史成片指标")
    return metrics


def _style_pointer(project_id: str, profile_id: str) -> dict:
    """读取并校验项目风格画像当前版本指针。

    参数:
        project_id: 画像所属项目 ID。
        profile_id: 项目内稳定画像 ID。

    返回:
        通过归属校验的当前版本指针。

    异常:
        ValueError: 指针不存在或归属、ID 被篡改时抛出。
    """
    pointer_id = _style_pointer_id(project_id, profile_id)
    pointer = _read("style_profiles", pointer_id)
    if (
        pointer.get("id") != pointer_id
        or pointer.get("project_id") != project_id
        or pointer.get("profile_id") != profile_id
        or not isinstance(pointer.get("current_version"), int)
        or not isinstance(pointer.get("current_version_id"), str)
    ):
        raise ValueError(f"风格画像当前指针已被篡改: {profile_id}")
    return pointer


def _style_version(
    project_id: str, profile_id: str, version_id: str
) -> StyleProfileVersion:
    """读取并校验不可变风格画像版本。

    参数:
        project_id: 画像所属项目 ID。
        profile_id: 项目内稳定画像 ID。
        version_id: 待读取不可变版本 ID。

    返回:
        通过严格 Schema 和归属校验的画像版本。

    异常:
        ValueError: 版本不存在、Schema 或归属被篡改时抛出。
    """
    try:
        profile = StyleProfileVersion.model_validate(
            _read("style_profile_versions", version_id)
        )
    except Exception as error:
        raise ValueError(f"风格画像版本已被篡改或不存在: {version_id}") from error
    if (
        profile.id != version_id
        or profile.project_id != project_id
        or profile.profile_id != profile_id
    ):
        raise ValueError(f"风格画像版本归属已被篡改: {version_id}")
    for evidence in profile.evidence:
        stored = _read("style_evidence", evidence.id)
        expected = evidence.model_dump(mode="json")
        if (
            stored.get("project_id") != project_id
            or stored.get("profile_id") != profile_id
            or not isinstance(stored.get("version"), int)
            or stored["version"] <= 0
            or not isinstance(stored.get("version_id"), str)
            or any(stored.get(key) != value for key, value in expected.items())
        ):
            raise ValueError(f"风格证据记录已被篡改: {evidence.id}")
    return profile


def _style_version_by_number(
    project_id: str, profile_id: str, version: int
) -> StyleProfileVersion:
    """按版本号读取项目内不可变风格画像。

    参数:
        project_id: 画像所属项目 ID。
        profile_id: 项目内稳定画像 ID。
        version: 待读取的正整数版本号。

    返回:
        匹配且通过归属校验的画像版本。

    异常:
        ValueError: 版本号无效、不存在或记录被篡改时抛出。
    """
    if version <= 0:
        raise ValueError("画像版本号必须大于零")
    matches = [
        record
        for record in _list_records("style_profile_versions")
        if record.get("project_id") == project_id
        and record.get("profile_id") == profile_id
        and record.get("version") == version
    ]
    if len(matches) != 1 or not isinstance(matches[0].get("id"), str):
        raise ValueError(f"风格画像版本不存在或记录冲突: {profile_id} v{version}")
    return _style_version(project_id, profile_id, matches[0]["id"])


def _persist_style_profile(profile: StyleProfileVersion) -> dict:
    """持久化不可变画像版本、证据及当前指针。

    参数:
        profile: 待持久化的新画像版本。

    返回:
        新画像版本的 JSON 字典。
    """
    payload = profile.model_dump(mode="json")
    if any(
        item.get("id") == profile.id for item in _list_records("style_profile_versions")
    ):
        raise ValueError(f"风格画像版本已存在，不能覆盖: {profile.id}")
    existing_evidence = {
        item.get("id"): item for item in _list_records("style_evidence")
    }
    for evidence in profile.evidence:
        existing = existing_evidence.get(evidence.id)
        expected = evidence.model_dump(mode="json")
        if existing is not None:
            if (
                existing.get("project_id") != profile.project_id
                or existing.get("profile_id") != profile.profile_id
                or not isinstance(existing.get("version"), int)
                or existing["version"] <= 0
                or not isinstance(existing.get("version_id"), str)
                or any(existing.get(key) != value for key, value in expected.items())
            ):
                raise ValueError(f"风格证据记录已被篡改: {evidence.id}")
    # 完成全部碰撞校验后写版本，最后更新当前指针，避免暴露不完整版本。
    _write("style_profile_versions", payload)
    for evidence in profile.evidence:
        if evidence.id in existing_evidence:
            continue
        expected = evidence.model_dump(mode="json")
        _write(
            "style_evidence",
            {
                **expected,
                "id": evidence.id,
                "project_id": profile.project_id,
                "profile_id": profile.profile_id,
                "version": profile.version,
                "version_id": profile.id,
            },
        )
    _write(
        "style_profiles",
        {
            "id": _style_pointer_id(profile.project_id, profile.profile_id),
            "project_id": profile.project_id,
            "profile_id": profile.profile_id,
            "content_type": profile.content_type,
            "current_version": profile.version,
            "current_version_id": profile.id,
            "updated_at": _now(),
        },
    )
    return payload


def _retrieval_capability() -> AnalysisCapabilityState:
    """生成本地确定性关键词检索能力状态。

    返回:
        检索能力状态。
    """
    return AnalysisCapabilityState(
        capability=AnalysisCapability.RETRIEVAL,
        status=CapabilityStatus.AVAILABLE,
        detail="已支持本地确定性关键词检索",
    )


def _create_transcriber() -> Transcriber | None:
    """按环境变量创建转录适配器。

    返回:
        显式配置 Whisper 模型时返回转录适配器，否则返回空值。
    """
    config = FasterWhisperConfig.from_env()
    if config is None:
        return None
    return FasterWhisperTranscriber(
        config.model_name, config.device, config.compute_type
    )


def _create_visual_analyzer() -> VisualAnalyzer | None:
    """按独立视觉环境变量创建视觉分析适配器。

    返回:
        显式配置视觉网关时返回视觉分析适配器，否则返回空值。
    """
    config = VisualAnalyzerConfig.from_env()
    return OpenAICompatibleVisualAnalyzer(config) if config else None


def _unavailable_capability(
    capability: AnalysisCapability,
    enabled: bool,
    configured: bool,
    detail: str | None = None,
) -> AnalysisCapabilityState:
    """生成未启用或未配置能力的状态。

    参数:
        capability: 待描述的分析能力。
        enabled: 本次调用是否启用该能力。
        configured: 当前环境是否已配置该能力。
        detail: 可选的明确不可用原因。

    返回:
        明确标记为不可用的能力状态。
    """
    resolved_detail = detail or (
        "本次分析未启用该能力" if not enabled else "能力未配置"
    )
    if detail is None and enabled and configured:
        resolved_detail = "基础分析失败，未执行该能力"
    return AnalysisCapabilityState(
        capability=capability,
        status=CapabilityStatus.UNAVAILABLE
        if not configured or not enabled
        else CapabilityStatus.FAILED,
        detail=resolved_detail,
    )


def _segment_transcript(
    spans: list[TranscriptSpan], start_ms: int, end_ms: int
) -> str | None:
    """合并与素材片段时间范围重叠的转录文本。

    参数:
        spans: 单个素材的一次完整转录结果。
        start_ms: 素材片段开始时间，单位为毫秒。
        end_ms: 素材片段结束时间，单位为毫秒。

    返回:
        合并后的转录文本；没有重叠文本时返回空值。
    """
    texts = [
        span.text for span in spans if span.start_ms < end_ms and span.end_ms > start_ms
    ]
    return " ".join(texts) or None


def _data_dir() -> Path:
    """获取并创建 MCP Server 本地数据目录。

    返回:
        MCP Server 本地数据目录绝对路径。

    异常:
        OSError: 数据目录无法创建时抛出。
        ValueError: 旧 JSON 记录损坏或与数据库冲突时抛出。
        sqlite3.Error: 数据库初始化、迁移或恢复失败时抛出。
    """
    path = Path(
        os.environ.get("VIDEO_AGENT_DATA_DIR", Path.home() / ".video-agent")
    ).resolve()
    path.mkdir(parents=True, exist_ok=True)
    _recover_interrupted_tasks(path)
    return path


def _recover_interrupted_tasks(data_dir: Path) -> None:
    """在 SQLite 中收口服务重启前遗留的异步任务，且不自动重放任务。

    参数:
        data_dir: 当前 MCP Server 使用的数据目录。

    异常:
        OSError: 遗留 JSON 记录无法读取时抛出。
        ValueError: 旧记录损坏、键名非法或与数据库冲突时抛出。
        sqlite3.Error: 数据库初始化、迁移、读取或写入失败时抛出。
    """
    with _STATE_LOCK:
        if data_dir in _RECOVERED_DATA_DIRS:
            return
        storage = SQLiteRecordStore(data_dir)
        for task in storage.list_records("tasks"):
            if task.get("status") not in {"queued", "running", "cancel_requested"}:
                continue
            cancelled = (
                task.get("cancel_requested") or task["status"] == "cancel_requested"
            )
            task.update(
                status="cancelled" if cancelled else "interrupted",
                message=(
                    "MCP Server 重启，取消请求已收口，任务未自动重放"
                    if cancelled
                    else "MCP Server 重启，任务已中断，未自动重放"
                ),
                result=None,
                updated_at=_now(),
                restart_reason="MCP Server 重启，进程内异步任务无法恢复",
            )
            storage.write("tasks", task)
        # 仅在完整扫描成功后登记，失败时允许下一次访问重新尝试。
        _RECOVERED_DATA_DIRS.add(data_dir)


def _write(kind: str, record: dict) -> dict:
    """原子写入一条 SQLite 业务记录。

    参数:
        kind: 记录类别。
        record: 必须包含 `id` 的可序列化记录。

    返回:
        原样返回写入的记录。

    异常:
        KeyError: 记录缺少 `id` 时抛出。
        TypeError: 记录无法序列化为 JSON 时抛出。
        ValueError: 记录类别或 ID 包含路径字符时抛出。
        sqlite3.Error: 数据库写入失败时抛出。
    """
    with _STATE_LOCK:
        return SQLiteRecordStore(_data_dir()).write(kind, record)


def _read(kind: str, record_id: str) -> dict:
    """读取一条本地 SQLite 业务记录。

    参数:
        kind: 记录类别。
        record_id: 记录稳定 ID。

    返回:
        解析后的记录字典。

    异常:
        ValueError: 记录不存在或键名非法时抛出。
        sqlite3.Error: 数据库读取失败时抛出。
    """
    with _STATE_LOCK:
        return SQLiteRecordStore(_data_dir()).read(kind, record_id)


def _delete(kind: str, record_id: str) -> bool:
    """删除一条本地 SQLite 业务记录。

    参数:
        kind: 记录类别。
        record_id: 待删除记录稳定 ID。

    返回:
        记录存在并被删除时返回 True，否则返回 False。

    异常:
        ValueError: 记录类别或 ID 包含路径字符时抛出。
        sqlite3.Error: 数据库删除失败时抛出。
    """
    with _STATE_LOCK:
        return SQLiteRecordStore(_data_dir()).delete(kind, record_id)


def _list_records(kind: str) -> list[dict]:
    """列出指定类别的全部 SQLite 业务记录。

    参数:
        kind: 记录类别。

    返回:
        按记录 ID 排序的记录字典列表。

    异常:
        ValueError: 记录类别包含路径字符时抛出。
        sqlite3.Error: 数据库读取失败时抛出。
    """
    with _STATE_LOCK:
        return SQLiteRecordStore(_data_dir()).list_records(kind)


def _analysis_cache_dir(cache_id: str) -> Path:
    """获取指定内容分析缓存的受控文件目录。

    参数:
        cache_id: 由内容指纹和分析签名生成的缓存 ID。

    返回:
        本地数据目录中的缓存文件绝对路径。

    异常:
        ValueError: 缓存 ID 包含路径字符时抛出。
        OSError: 缓存目录无法创建时抛出。
    """
    if Path(cache_id).name != cache_id:
        raise ValueError("分析缓存 ID 不得包含路径字符")
    path = (_data_dir() / "analysis-cache" / cache_id).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _persist_analysis_cache(
    analysis: MaterialAnalysis,
    segments: list[MaterialSegment],
    transcript_spans: list[TranscriptSpan],
) -> None:
    """将已完成分析转换为不绑定项目路径的跨项目缓存。

    参数:
        analysis: 已完成且含内容指纹和配置签名的素材分析。
        segments: 当前素材的全部可信片段。
        transcript_spans: 当前素材的逐句转录结果。

    异常:
        ValueError: 分析状态或缓存身份不满足持久化条件时抛出。
        OSError: 关键帧或缓存目录无法复制时抛出。
    """
    if (
        analysis.status != MaterialAnalysisStatus.COMPLETED
        or analysis.content_sha256 is None
        or analysis.analysis_signature is None
    ):
        raise ValueError("仅允许缓存具有内容指纹和配置签名的完整分析")
    cache_id = build_analysis_cache_id(
        analysis.content_sha256, analysis.analysis_signature
    )
    cache_dir = _analysis_cache_dir(cache_id)
    cached_segments: list[dict] = []
    for segment in segments:
        payload = segment.model_dump(
            mode="json", exclude={"id", "project_id", "material_id"}
        )
        keyframe_path = payload.pop("keyframe_path")
        cached_keyframe = None
        if keyframe_path:
            cached_path = cache_dir / f"segment_{segment.index}.jpg"
            shutil.copy2(Path(keyframe_path), cached_path)
            cached_keyframe = cached_path.name
        payload["cached_keyframe"] = cached_keyframe
        cached_segments.append(payload)
    now = _now()
    try:
        existing = _read("content_analysis_caches", cache_id)
    except ValueError:
        existing = {}
    _write(
        "content_analysis_caches",
        {
            "id": cache_id,
            "content_sha256": analysis.content_sha256,
            "analysis_signature": analysis.analysis_signature,
            "status": analysis.status,
            "capabilities": [
                item.model_dump(mode="json") for item in analysis.capabilities
            ],
            "segments": cached_segments,
            "transcript_spans": [
                span.model_dump(mode="json") for span in transcript_spans
            ],
            "limitations": analysis.limitations,
            "failures": analysis.failures,
            "created_at": existing.get("created_at", now),
            "updated_at": now,
            "last_hit_at": existing.get("last_hit_at"),
            "hit_count": existing.get("hit_count", 0),
        },
    )


def _restore_analysis_cache(
    *,
    project_id: str,
    material: dict,
    analysis_signature: str,
    analysis_dir: Path,
) -> MaterialAnalysis | None:
    """尝试将跨项目内容缓存恢复为当前项目的分析记录。

    参数:
        project_id: 当前项目 ID。
        material: 当前扫描索引中的素材记录。
        analysis_signature: 本次分析配置签名。
        analysis_dir: 当前项目授权输出目录内的分析目录。

    返回:
        缓存命中时返回重建后的素材分析，否则返回空值。

    异常:
        OSError: 缓存关键帧或项目分析目录无法读取或写入时抛出。
        pydantic.ValidationError: 缓存结构被篡改时抛出。
    """
    content_sha256 = material["content_sha256"]
    cache_id = build_analysis_cache_id(content_sha256, analysis_signature)
    try:
        cache = _read("content_analysis_caches", cache_id)
    except ValueError:
        return None
    if (
        cache.get("content_sha256") != content_sha256
        or cache.get("analysis_signature") != analysis_signature
        or cache.get("status") != MaterialAnalysisStatus.COMPLETED
    ):
        return None
    material_id = material["id"]
    cache_dir = _analysis_cache_dir(cache_id)
    segment_ids: list[str] = []
    for cached in cache["segments"]:
        index = cached["index"]
        segment_id = stable_segment_id(
            material_id, index, cached["start_ms"], cached["end_ms"]
        )
        cached_keyframe = cached.get("cached_keyframe")
        keyframe_path = None
        if cached_keyframe:
            source = (cache_dir / Path(cached_keyframe).name).resolve()
            destination = _require_within(
                analysis_dir / material_id / f"{segment_id}.jpg", analysis_dir
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            keyframe_path = str(destination)
        payload = {
            key: value for key, value in cached.items() if key != "cached_keyframe"
        }
        segment = MaterialSegment(
            **payload,
            id=segment_id,
            project_id=project_id,
            material_id=material_id,
            keyframe_path=keyframe_path,
        )
        _write("material_segments", segment.model_dump(mode="json"))
        segment_ids.append(segment_id)
    spans = [TranscriptSpan.model_validate(item) for item in cache["transcript_spans"]]
    if spans:
        _write(
            "material_transcripts",
            {
                "id": material_id,
                "project_id": project_id,
                "material_id": material_id,
                "spans": [span.model_dump(mode="json") for span in spans],
            },
        )
    analysis = MaterialAnalysis(
        id=material_id,
        project_id=project_id,
        material_id=material_id,
        relative_path=material["relative_path"],
        size_bytes=material["size_bytes"],
        mtime_ns=material["mtime_ns"],
        content_sha256=content_sha256,
        analysis_signature=analysis_signature,
        cache_hit=True,
        status=cache["status"],
        capabilities=cache["capabilities"],
        segment_ids=segment_ids,
        limitations=cache["limitations"],
        failures=cache["failures"],
        analyzed_at=_now(),
    )
    _write("material_analyses", analysis.model_dump(mode="json"))
    cache.update(
        last_hit_at=_now(),
        hit_count=int(cache.get("hit_count", 0)) + 1,
    )
    _write("content_analysis_caches", cache)
    return analysis


def _clear_material_analysis(
    material_id: str, analysis_dir: Path, *, delete_analysis: bool
) -> None:
    """安全删除单素材旧片段记录和授权目录内关键帧。

    参数:
        material_id: 待清理素材稳定 ID。
        analysis_dir: 项目授权输出目录下的分析产物目录。
        delete_analysis: 是否同时删除素材分析记录。

    异常:
        ValueError: 关键帧路径越过授权分析目录时抛出。
        OSError: 关键帧或记录无法删除时抛出。
    """
    for record in _list_records("material_segments"):
        if record.get("material_id") != material_id:
            continue
        keyframe_path = record.get("keyframe_path")
        if keyframe_path:
            keyframe = _require_within(Path(keyframe_path), analysis_dir)
            keyframe.unlink(missing_ok=True)
        _delete("material_segments", record["id"])
    _delete("material_transcripts", material_id)
    material_dir = _require_within(analysis_dir / material_id, analysis_dir)
    if material_dir.is_dir():
        for path in sorted(
            material_dir.rglob("*"), key=lambda item: len(item.parts), reverse=True
        ):
            authorized = _require_within(path, analysis_dir)
            if authorized.is_file() or authorized.is_symlink():
                authorized.unlink(missing_ok=True)
            elif authorized.is_dir():
                authorized.rmdir()
        material_dir.rmdir()
    if delete_analysis:
        _delete("material_analyses", material_id)


def _require_within(path: Path, directory: Path, *, must_exist: bool = False) -> Path:
    """校验路径位于指定授权目录内。

    参数:
        path: 待校验的文件或目录路径。
        directory: 允许访问的授权目录。
        must_exist: 是否要求待校验路径当前存在。

    返回:
        解析符号链接后的绝对路径。

    异常:
        ValueError: 路径越过授权目录或要求存在但实际不存在时抛出。
    """
    resolved, root = path.resolve(), directory.resolve()
    if must_exist and not resolved.exists():
        raise ValueError(f"授权路径不存在: {resolved}")
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError(f"路径越过授权目录: {resolved}") from error
    return resolved


def _authorized_project(project_id: str) -> dict:
    """读取项目并校验创建时固化的目录授权。

    参数:
        project_id: 待读取项目 ID。

    返回:
        通过授权校验的项目记录。

    异常:
        ValueError: 项目记录、项目 ID 或授权目录被篡改时抛出。
        OSError: 记录无法读取时抛出。
    """
    project = _read("projects", project_id)
    authorization = _read("project_authorizations", project_id)
    if (
        project.get("id") != project_id
        or authorization.get("id") != project_id
        or project.get("materials_dir") != authorization.get("materials_dir")
        or project.get("output_dir") != authorization.get("output_dir")
        or project.get("finished_videos_dir")
        != authorization.get("finished_videos_dir")
        or project.get("allow_remote_visual_analysis", False)
        != authorization.get("allow_remote_visual_analysis", False)
    ):
        raise ValueError(f"项目记录授权信息已被篡改: {project_id}")
    project.setdefault("finished_videos_dir", None)
    project.setdefault("allow_remote_visual_analysis", False)
    return project


def _authorized_edit(edit_id: str) -> tuple[dict, dict]:
    """读取剪辑并校验项目归属及全部素材引用。

    参数:
        edit_id: 待读取剪辑 ID。

    返回:
        通过授权校验的剪辑记录和所属项目记录。

    异常:
        ValueError: 剪辑归属被篡改、素材不存在或素材越过授权目录时抛出。
        OSError: 记录无法读取时抛出。
    """
    edit = _read("edits", edit_id)
    binding = _read("edit_authorizations", edit_id)
    if edit.get("id") != edit_id or edit.get("project_id") != binding.get("project_id"):
        raise ValueError(f"剪辑记录归属已被篡改: {edit_id}")
    project = _authorized_project(edit["project_id"])
    timeline = Timeline.model_validate(edit["timeline"])
    materials = Path(project["materials_dir"])
    for track in timeline.tracks:
        for clip in track.clips:
            if clip.source is not None:
                _require_within(Path(clip.source), materials, must_exist=True)
    return edit, project


def _new_task(task_type: str, project_id: str, edit_id: str | None = None) -> dict:
    """创建排队中的本地任务记录。

    参数:
        task_type: 任务业务类型。
        project_id: 任务所属项目 ID。
        edit_id: 任务关联的剪辑 ID；无关联剪辑时为空。

    返回:
        已持久化的任务记录。
    """
    task = {
        "id": f"task_{uuid4().hex}",
        "type": task_type,
        "project_id": project_id,
        "edit_id": edit_id,
        "status": "queued",
        "progress": 0,
        "current": 0,
        "total": 0,
        "phase": task_type,
        "message": "任务已排队",
        "cancel_requested": False,
        "created_at": _now(),
        "updated_at": _now(),
    }
    return _write("tasks", task)


def _update_task_progress(
    task_id: str,
    current: int,
    total: int,
    phase: str,
    message: str,
) -> dict:
    """持久化后台任务的可展示进度。

    参数:
        task_id: 待更新的任务ID。
        current: 当前处理到的素材序号，未开始时为0。
        total: 本阶段素材总数。
        phase: 当前处理阶段标识。
        message: 面向用户的进度说明。

    返回:
        更新后的任务记录。

    异常:
        ValueError: 进度范围、阶段或消息不合法时抛出。
    """
    if total < 0 or current < 0 or current > total:
        raise ValueError("任务进度范围不合法")
    if not phase.strip() or not message.strip():
        raise ValueError("任务阶段和进度说明不能为空")
    progress = round(current * 100 / total) if total else 0
    with _STATE_LOCK:
        task = _read("tasks", task_id)
        task.update(
            progress=progress,
            current=current,
            total=total,
            phase=phase,
            message=message,
            updated_at=_now(),
        )
        return _write("tasks", task)


def _finish_task(
    task: dict, status: str, message: str, result: dict | None = None
) -> dict:
    """更新并持久化任务最终状态。

    参数:
        task: 待更新的任务记录。
        status: 最终状态，通常为 completed 或 failed。
        message: 面向用户的状态说明。
        result: 可选的任务结果摘要。

    返回:
        已持久化的任务记录。
    """
    with _STATE_LOCK:
        current = _read("tasks", task["id"])
        # 外部命令无法安全中断时，完成后仍以取消结果收口，不能覆盖用户取消请求。
        if current.get("cancel_requested"):
            status, message, result = "cancelled", "任务已取消", None
        current.update(
            status=status,
            progress=100
            if status in {"completed", "cancelled"}
            else current["progress"],
            message=message,
            result=result,
            updated_at=_now(),
        )
        return _write("tasks", current)


def _run_task(task_id: str, operation: Callable[[], tuple[str, dict | None]]) -> None:
    """在后台线程执行任务并持久化最终状态。

    参数:
        task_id: 待执行任务 ID。
        operation: 执行业务操作并返回完成消息和可选结果的函数。
    """
    with _STATE_LOCK:
        task = _read("tasks", task_id)
        if task.get("cancel_requested"):
            _finish_task(task, "cancelled", "任务已取消")
            return
        task.update(status="running", message="任务执行中", updated_at=_now())
        _write("tasks", task)
    try:
        message, result = operation()
        _finish_task(task, "completed", message, result)
    except Exception as error:
        _finish_task(task, "failed", _safe_error_message(error))


def _submit_task(task: dict, operation: Callable[[], tuple[str, dict | None]]) -> dict:
    """提交后台任务并立即返回排队记录。

    参数:
        task: 已持久化的排队任务记录。
        operation: 后台执行业务操作的函数。

    返回:
        提交时的排队任务记录。
    """
    _EXECUTOR.submit(_run_task, task["id"], operation)
    return task


@mcp.tool()
def project_create(
    name: str,
    materials_dir: str,
    output_dir: str,
    finished_videos_dir: str | None = None,
    allow_remote_visual_analysis: bool = False,
) -> dict:
    """创建本地视频项目并授权素材和输出目录。

    参数:
        name: 项目显示名称。
        materials_dir: 用户授权读取的现有素材目录。
        output_dir: 项目预览等产物的输出目录。
        finished_videos_dir: 可选的只读历史成片授权目录。
        allow_remote_visual_analysis: 是否授权历史成片执行远程视觉分析。

    返回:
        新建项目记录。

    异常:
        ValueError: 名称为空、素材目录或历史成片目录不存在时抛出。
        OSError: 输出目录或项目记录无法创建时抛出。
    """
    if not name.strip():
        raise ValueError("项目名称不能为空")
    materials, output, finished_videos = _validate_project_directories(
        Path(materials_dir),
        Path(output_dir),
        Path(finished_videos_dir) if finished_videos_dir else None,
    )
    if not materials.is_dir():
        raise ValueError(f"素材目录不存在: {materials}")
    if finished_videos is not None and not finished_videos.is_dir():
        raise ValueError(f"历史成片目录不存在: {finished_videos}")
    output.mkdir(parents=True, exist_ok=True)
    project = {
        "id": f"project_{uuid4().hex}",
        "name": name.strip(),
        "materials_dir": str(materials),
        "output_dir": str(output),
        "finished_videos_dir": str(finished_videos) if finished_videos else None,
        "allow_remote_visual_analysis": allow_remote_visual_analysis,
        "created_at": _now(),
        "updated_at": _now(),
    }
    _write(
        "project_authorizations",
        {
            "id": project["id"],
            "materials_dir": str(materials),
            "output_dir": str(output),
            "finished_videos_dir": project["finished_videos_dir"],
            "allow_remote_visual_analysis": allow_remote_visual_analysis,
        },
    )
    return _write("projects", project)


@mcp.tool()
def project_update(
    project_id: str,
    finished_videos_dir: str | None = None,
    allow_remote_visual_analysis: bool | None = None,
    clear_finished_videos_dir: bool = False,
) -> dict:
    """更新项目可变的历史成片授权设置。

    参数:
        project_id: 待更新项目 ID。
        finished_videos_dir: 显式设置的新历史成片只读目录；不传时保持不变。
        allow_remote_visual_analysis: 显式设置是否允许远程视觉分析；不传时保持不变。
        clear_finished_videos_dir: 是否显式清除历史成片目录授权。

    返回:
        更新后的项目记录。

    异常:
        ValueError: 项目授权被篡改、目录不存在、参数冲突或未指定更新项时抛出。
        OSError: 项目或授权记录无法读写时抛出。
    """
    project = _authorized_project(project_id)
    if finished_videos_dir is not None and clear_finished_videos_dir:
        raise ValueError("不能同时设置和清除历史成片目录")
    if (
        finished_videos_dir is None
        and allow_remote_visual_analysis is None
        and not clear_finished_videos_dir
    ):
        raise ValueError("未指定需要更新的项目设置")
    if finished_videos_dir is not None:
        finished_videos = Path(finished_videos_dir)
        if not finished_videos.is_dir():
            raise ValueError(f"历史成片目录不存在: {finished_videos}")
        project["finished_videos_dir"] = str(finished_videos)
    elif clear_finished_videos_dir:
        project["finished_videos_dir"] = None
    if allow_remote_visual_analysis is not None:
        project["allow_remote_visual_analysis"] = allow_remote_visual_analysis
    materials, output, finished_videos = _validate_project_directories(
        Path(project["materials_dir"]),
        Path(project["output_dir"]),
        Path(project["finished_videos_dir"])
        if project["finished_videos_dir"] is not None
        else None,
    )
    project["materials_dir"] = str(materials)
    project["output_dir"] = str(output)
    project["finished_videos_dir"] = (
        str(finished_videos) if finished_videos is not None else None
    )
    project["updated_at"] = _now()
    authorization = {
        "id": project_id,
        "materials_dir": project["materials_dir"],
        "output_dir": project["output_dir"],
        "finished_videos_dir": project["finished_videos_dir"],
        "allow_remote_visual_analysis": project["allow_remote_visual_analysis"],
    }
    with _STATE_LOCK:
        _write("project_authorizations", authorization)
        return _write("projects", project)


@mcp.tool()
def project_scan_materials(project_id: str) -> dict:
    """提交扫描项目授权目录的后台任务。

    参数:
        project_id: 待扫描项目 ID。

    返回:
        已排队的扫描任务记录。

    异常:
        ValueError: 项目记录或目录授权被篡改时抛出。
        OSError: 项目记录或任务记录无法读写时抛出。
    """
    _authorized_project(project_id)
    task = _new_task("scan_materials", project_id)

    def operation() -> tuple[str, dict]:
        """扫描授权素材并持久化媒体索引。

        返回:
            完成消息和扫描结果摘要。
        """
        project = _authorized_project(project_id)
        materials_dir = Path(project["materials_dir"])
        # 解析符号链接后再次检查，避免授权目录内的链接指向外部文件。
        paths = sorted(
            _require_within(path, materials_dir, must_exist=True)
            for path in materials_dir.rglob("*")
            if path.is_file()
            and path.suffix.lower() in MEDIA_EXTENSIONS
            and path.resolve().is_relative_to(materials_dir)
        )
        materials, failures = [], []
        _update_task_progress(
            task["id"], 0, len(paths), "scan", f"已发现 {len(paths)} 个媒体文件"
        )
        for position, path in enumerate(paths, start=1):
            _update_task_progress(
                task["id"],
                position,
                len(paths),
                "scan",
                f"正在扫描第 {position}/{len(paths)} 个素材：{path.name}",
            )
            try:
                relative_path = path.relative_to(materials_dir).as_posix()
                material = probe_media(path).model_dump(mode="json")
                material.update(
                    id=_material_id(project_id, relative_path),
                    relative_path=relative_path,
                    mtime_ns=path.stat().st_mtime_ns,
                    content_sha256=hash_file_sha256(path),
                    hash_algorithm="sha256",
                )
                materials.append(material)
            except Exception as error:
                failures.append(
                    {"path": str(path), "error": _safe_error_message(error)}
                )
        index = {
            "id": project_id,
            "materials": materials,
            "failures": failures,
            "updated_at": _now(),
        }
        _write("materials", index)
        return (
            f"扫描完成，共索引 {len(materials)} 个媒体文件",
            {"count": len(materials), "failed": len(failures)},
        )

    return _submit_task(task, operation)


@mcp.tool()
def project_analyze_materials(
    project_id: str,
    force: bool = False,
    enable_transcription: bool = True,
    enable_vision: bool = True,
) -> dict:
    """提交项目视频素材分析后台任务。

    参数:
        project_id: 待分析项目 ID。
        force: 是否忽略素材大小和修改时间并强制重建分析。
        enable_transcription: 是否尝试执行已配置的语音转录能力。
        enable_vision: 是否尝试执行已配置的关键帧视觉分析能力。

    返回:
        已排队的分析任务记录。

    异常:
        ValueError: 项目未扫描、项目记录或目录授权被篡改时抛出。
        OSError: 项目、素材索引或任务记录无法读写时抛出。
    """
    _authorized_project(project_id)
    _read("materials", project_id)
    task = _new_task("analyze_materials", project_id)

    def operation() -> tuple[str, dict]:
        """分析项目视频素材并持久化片段和项目报告。

        返回:
            完成消息和分析报告摘要。
        """
        project = _authorized_project(project_id)
        transcriber = _create_transcriber() if enable_transcription else None
        visual_analyzer, visual_denial = (
            _create_project_visual_analyzer(project) if enable_vision else (None, None)
        )
        materials_dir = Path(project["materials_dir"])
        output_dir = Path(project["output_dir"])
        analysis_dir = _require_within(output_dir / "analysis", output_dir)
        analysis_dir.mkdir(parents=True, exist_ok=True)
        analysis_signature = _analysis_signature(enable_transcription, enable_vision)
        index = _read("materials", project_id)
        videos = [
            item
            for item in index["materials"]
            if Path(item["path"]).suffix.lower() in VIDEO_EXTENSIONS
            and any(stream["type"] == "video" for stream in item["streams"])
        ]
        _update_task_progress(
            task["id"], 0, len(videos), "analysis", f"准备分析 {len(videos)} 个视频素材"
        )
        analyzed = skipped = reused = failed = 0
        failures: list[dict[str, str]] = []
        limitations: set[str] = {"尚无向量或模型语义片段检索"}
        if enable_transcription and transcriber is None:
            limitations.add("转录能力未配置")
        if enable_vision and visual_analyzer is None:
            limitations.add(visual_denial or "视觉分析能力未配置")
        analysis_ids: list[str] = []
        current_material_ids = {material["id"] for material in videos}
        project_analysis_ids = {
            record["material_id"]
            for record in [
                *_list_records("material_analyses"),
                *_list_records("material_segments"),
            ]
            if record.get("project_id") == project_id
        }
        for removed_material_id in project_analysis_ids - current_material_ids:
            _clear_material_analysis(
                removed_material_id, analysis_dir, delete_analysis=True
            )
        for position, material in enumerate(videos, start=1):
            _update_task_progress(
                task["id"],
                position,
                len(videos),
                "analysis",
                f"正在分析第 {position}/{len(videos)} 个素材：{Path(material['path']).name}",
            )
            material_id = material["id"]
            analysis_ids.append(material_id)
            try:
                source = _require_within(
                    Path(material["path"]), materials_dir, must_exist=True
                )
                if not force:
                    try:
                        existing = MaterialAnalysis.model_validate(
                            _read("material_analyses", material_id)
                        )
                    except ValueError:
                        existing = None
                    if (
                        existing is not None
                        and existing.status == MaterialAnalysisStatus.COMPLETED
                        and existing.content_sha256 == material.get("content_sha256")
                        and existing.analysis_signature == analysis_signature
                        and (
                            transcriber is None
                            or any(
                                state.capability == AnalysisCapability.TRANSCRIPTION
                                and state.status == CapabilityStatus.AVAILABLE
                                for state in existing.capabilities
                            )
                        )
                        and (
                            visual_analyzer is None
                            or any(
                                state.capability == AnalysisCapability.VISUAL_ANALYSIS
                                and state.status == CapabilityStatus.AVAILABLE
                                for state in existing.capabilities
                            )
                        )
                    ):
                        skipped += 1
                        limitations.update(existing.limitations)
                        if existing.failures:
                            failures.append(
                                {
                                    "material_id": material_id,
                                    "error": "; ".join(existing.failures),
                                }
                            )
                        continue

                    cached = _restore_analysis_cache(
                        project_id=project_id,
                        material=material,
                        analysis_signature=analysis_signature,
                        analysis_dir=analysis_dir,
                    )
                    if cached is not None:
                        reused += 1
                        limitations.update(cached.limitations)
                        continue

                # 重建前撤销旧片段，确保失败或边界变化后旧结果不会进入后续检索。
                _clear_material_analysis(
                    material_id, analysis_dir, delete_analysis=False
                )
                boundaries, shot_capability, material_limits = detect_video_segments(
                    source, material["duration_ms"] or 0
                )
                if transcriber is None:
                    material_limits.append(
                        "转录能力未配置"
                        if enable_transcription
                        else "本次分析未启用转录能力"
                    )
                if visual_analyzer is None:
                    material_limits.append(
                        "视觉分析能力未配置"
                        if enable_vision
                        else "本次分析未启用视觉分析能力"
                    )
                segment_ids: list[str] = []
                segment_records: list[MaterialSegment] = []
                keyframe_failures: list[str] = []
                optional_failures: list[str] = []
                transcript_spans: list[TranscriptSpan] = []
                if transcriber is None:
                    transcription_capability = _unavailable_capability(
                        AnalysisCapability.TRANSCRIPTION,
                        enable_transcription,
                        configured=False,
                    )
                else:
                    try:
                        transcript_spans = transcriber.transcribe(source)
                        _write(
                            "material_transcripts",
                            {
                                "id": material_id,
                                "project_id": project_id,
                                "material_id": material_id,
                                "spans": [
                                    span.model_dump(mode="json")
                                    for span in transcript_spans
                                ],
                            },
                        )
                        transcription_capability = AnalysisCapabilityState(
                            capability=AnalysisCapability.TRANSCRIPTION,
                            status=CapabilityStatus.AVAILABLE,
                            detail=f"已完成素材级转录，共 {len(transcript_spans)} 个文本片段",
                        )
                    except CapabilityUnavailableError as error:
                        safe_error = _safe_error_message(error)
                        material_limits.append(safe_error)
                        transcription_capability = AnalysisCapabilityState(
                            capability=AnalysisCapability.TRANSCRIPTION,
                            status=CapabilityStatus.UNAVAILABLE,
                            detail=safe_error,
                        )
                    except Exception as error:
                        message = f"转录失败: {_safe_error_message(error)}"
                        optional_failures.append(message)
                        transcription_capability = AnalysisCapabilityState(
                            capability=AnalysisCapability.TRANSCRIPTION,
                            status=CapabilityStatus.FAILED,
                            detail=message,
                        )

                visual_failures: list[str] = []
                visual_unavailable_reason = None
                visual_successes = 0
                for segment_index, (start_ms, end_ms, kind) in enumerate(boundaries):
                    segment_id = stable_segment_id(
                        material_id, segment_index, start_ms, end_ms
                    )
                    keyframe = _require_within(
                        analysis_dir / material_id / f"{segment_id}.jpg", analysis_dir
                    )
                    visual_summary = None
                    visual_confidence = None
                    labels = []
                    keyframe_path: str | None = None
                    temp_frames: list[Path] = []
                    try:
                        positions = sample_keyframe_positions(start_ms, end_ms)
                        mid_index = len(positions) // 2
                        extracted_bytes: list[bytes] = []
                        for i, pos_ms in enumerate(positions):
                            if i == mid_index:
                                frame_path = keyframe
                            else:
                                frame_path = _require_within(
                                    analysis_dir
                                    / material_id
                                    / f"{segment_id}_frame{i}.jpg",
                                    analysis_dir,
                                )
                                temp_frames.append(frame_path)
                            ext = extract_keyframe(source, pos_ms, frame_path)
                            extracted_bytes.append(Path(ext).read_bytes())
                            if i == mid_index:
                                keyframe_path = str(
                                    _require_within(
                                        Path(ext), analysis_dir, must_exist=True
                                    )
                                )
                        if (
                            visual_analyzer is not None
                            and visual_unavailable_reason is None
                        ):
                            try:
                                frame_input = (
                                    extracted_bytes
                                    if len(extracted_bytes) > 1
                                    else extracted_bytes[0]
                                )
                                observation = visual_analyzer.analyze_keyframe(
                                    frame_input
                                )
                                visual_summary = observation.summary
                                visual_confidence = observation.confidence
                                labels = [
                                    {
                                        "name": tag.name,
                                        "source": tag.source,
                                        "confidence": tag.confidence,
                                    }
                                    for tag in observation.tags
                                ]
                                for field_name in (
                                    "shot_size",
                                    "emotion",
                                    "color_mood",
                                    "camera_movement",
                                    "scene_type",
                                ):
                                    value = getattr(observation, field_name, None)
                                    if value is not None:
                                        labels.append(
                                            {
                                                "name": f"{field_name}:{value}",
                                                "source": "vision_structured",
                                                "confidence": observation.confidence,
                                            }
                                        )
                                visual_successes += 1
                            except CapabilityUnavailableError as error:
                                visual_unavailable_reason = _safe_error_message(error)
                            except Exception as error:
                                visual_failures.append(
                                    f"{segment_id}: 视觉分析失败: "
                                    f"{_safe_error_message(error)}"
                                )
                    except Exception as error:
                        keyframe.unlink(missing_ok=True)
                        keyframe_path = None
                        keyframe_failures.append(
                            f"{segment_id}: {_safe_error_message(error)}"
                        )
                    finally:
                        for tmp in temp_frames:
                            tmp.unlink(missing_ok=True)
                    segment = MaterialSegment(
                        id=segment_id,
                        project_id=project_id,
                        material_id=material_id,
                        index=segment_index,
                        kind=kind,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        keyframe_path=keyframe_path,
                        transcript=_segment_transcript(
                            transcript_spans, start_ms, end_ms
                        ),
                        visual_summary=visual_summary,
                        visual_confidence=visual_confidence,
                        labels=labels,
                    )
                    _write("material_segments", segment.model_dump(mode="json"))
                    segment_ids.append(segment_id)
                    segment_records.append(segment)

                keyframe_capability = AnalysisCapabilityState(
                    capability=AnalysisCapability.KEYFRAME_EXTRACTION,
                    status=(
                        CapabilityStatus.FAILED
                        if keyframe_failures
                        else CapabilityStatus.AVAILABLE
                    ),
                    detail=(
                        f"{len(keyframe_failures)} 个片段关键帧抽取失败"
                        if keyframe_failures
                        else "已为每个片段抽取关键帧（长片段多帧采样）"
                    ),
                )
                if visual_analyzer is None:
                    visual_capability = _unavailable_capability(
                        AnalysisCapability.VISUAL_ANALYSIS,
                        enable_vision,
                        configured=False,
                        detail=visual_denial,
                    )
                elif visual_unavailable_reason is not None:
                    material_limits.append(visual_unavailable_reason)
                    visual_capability = AnalysisCapabilityState(
                        capability=AnalysisCapability.VISUAL_ANALYSIS,
                        status=CapabilityStatus.UNAVAILABLE,
                        detail=visual_unavailable_reason,
                    )
                elif visual_failures or not visual_successes:
                    detail = (
                        f"{len(visual_failures)} 个片段视觉分析失败"
                        if visual_failures
                        else "没有成功关键帧可供视觉分析"
                    )
                    visual_capability = AnalysisCapabilityState(
                        capability=AnalysisCapability.VISUAL_ANALYSIS,
                        status=CapabilityStatus.FAILED,
                        detail=detail,
                    )
                    if not visual_failures:
                        visual_failures.append(detail)
                else:
                    visual_capability = AnalysisCapabilityState(
                        capability=AnalysisCapability.VISUAL_ANALYSIS,
                        status=CapabilityStatus.AVAILABLE,
                        detail=f"已分析 {visual_successes} 个成功关键帧",
                    )
                optional_failures.extend(visual_failures)
                all_failures = [*keyframe_failures, *optional_failures]
                analysis = MaterialAnalysis(
                    id=material_id,
                    project_id=project_id,
                    material_id=material_id,
                    relative_path=material["relative_path"],
                    size_bytes=material["size_bytes"],
                    mtime_ns=material["mtime_ns"],
                    content_sha256=material["content_sha256"],
                    analysis_signature=analysis_signature,
                    status=(
                        MaterialAnalysisStatus.PARTIAL
                        if all_failures
                        else MaterialAnalysisStatus.COMPLETED
                    ),
                    capabilities=[
                        shot_capability,
                        keyframe_capability,
                        transcription_capability,
                        visual_capability,
                        _retrieval_capability(),
                    ],
                    segment_ids=segment_ids,
                    limitations=material_limits,
                    failures=all_failures,
                    analyzed_at=_now(),
                )
                _write("material_analyses", analysis.model_dump(mode="json"))
                if analysis.status == MaterialAnalysisStatus.COMPLETED:
                    _persist_analysis_cache(analysis, segment_records, transcript_spans)
                limitations.update(material_limits)
                if keyframe_failures:
                    limitations.add("部分片段未能抽取关键帧")
                if all_failures:
                    failures.append(
                        {"material_id": material_id, "error": "; ".join(all_failures)}
                    )
                analyzed += 1
            except Exception as error:
                message = _safe_error_message(error)
                failed += 1
                failures.append({"material_id": material_id, "error": message})
                _clear_material_analysis(
                    material_id, analysis_dir, delete_analysis=False
                )
                failed_analysis = MaterialAnalysis(
                    id=material_id,
                    project_id=project_id,
                    material_id=material_id,
                    relative_path=material["relative_path"],
                    size_bytes=material["size_bytes"],
                    mtime_ns=material["mtime_ns"],
                    content_sha256=material.get("content_sha256"),
                    analysis_signature=analysis_signature,
                    status=MaterialAnalysisStatus.FAILED,
                    capabilities=[
                        AnalysisCapabilityState(
                            capability=AnalysisCapability.SHOT_DETECTION,
                            status=CapabilityStatus.FAILED,
                            detail=message,
                        ),
                        AnalysisCapabilityState(
                            capability=AnalysisCapability.KEYFRAME_EXTRACTION,
                            status=CapabilityStatus.FAILED,
                            detail="素材基础分析失败，未抽取关键帧",
                        ),
                        _unavailable_capability(
                            AnalysisCapability.TRANSCRIPTION,
                            enable_transcription,
                            configured=transcriber is not None,
                        ),
                        _unavailable_capability(
                            AnalysisCapability.VISUAL_ANALYSIS,
                            enable_vision,
                            configured=visual_analyzer is not None,
                            detail=visual_denial,
                        ),
                        _retrieval_capability(),
                    ],
                    segment_ids=[],
                    failures=[message],
                    analyzed_at=_now(),
                )
                _write("material_analyses", failed_analysis.model_dump(mode="json"))

        report = AnalysisReport(
            id=project_id,
            project_id=project_id,
            total=len(videos),
            analyzed=analyzed,
            skipped=skipped,
            reused=reused,
            failed=failed,
            material_analysis_ids=analysis_ids,
            failures=failures,
            limitations=sorted(limitations),
            updated_at=_now(),
        )
        _write("analysis_reports", report.model_dump(mode="json"))
        return (
            f"分析完成，处理 {analyzed} 个，复用 {reused} 个，跳过 {skipped} 个，失败 {failed} 个",
            report.model_dump(mode="json"),
        )

    return _submit_task(task, operation)


@mcp.tool()
def project_get_analysis_report(project_id: str) -> dict:
    """读取项目最近一次素材分析报告。

    参数:
        project_id: 待读取分析报告的项目 ID。

    返回:
        项目最近一次基础分析报告。

    异常:
        ValueError: 项目、授权或分析报告不存在时抛出。
        OSError: 项目或分析报告无法读取时抛出。
    """
    _authorized_project(project_id)
    return AnalysisReport.model_validate(
        _read("analysis_reports", project_id)
    ).model_dump(mode="json")


@mcp.tool()
def project_analyze_finished_videos(project_id: str, content_type: str) -> dict:
    """提交授权历史成片目录的确定性指标分析任务。

    参数:
        project_id: 待分析项目 ID。
        content_type: 本批历史成片所属内容类型。

    返回:
        已排队的历史成片分析任务记录。

    异常:
        ValueError: 内容类型为空、项目授权被篡改或未授权历史成片目录时抛出。
        OSError: 项目或任务记录无法读写时抛出。
    """
    project = _authorized_project(project_id)
    if not content_type.strip():
        raise ValueError("内容类型不能为空")
    if project["finished_videos_dir"] is None:
        raise ValueError("项目未授权历史成片目录")
    _require_within(
        Path(project["finished_videos_dir"]),
        Path(project["finished_videos_dir"]),
        must_exist=True,
    )
    task = _new_task("analyze_finished_videos", project_id)

    def operation() -> tuple[str, dict]:
        """扫描历史成片并持久化可信确定性指标与报告。

        返回:
            完成消息和历史成片分析报告。
        """
        current = _authorized_project(project_id)
        finished_dir_value = current["finished_videos_dir"]
        if finished_dir_value is None:
            raise ValueError("项目历史成片目录授权已被清除")
        finished_dir = Path(finished_dir_value)
        _require_within(finished_dir, finished_dir, must_exist=True)
        paths = sorted(
            _require_within(path, finished_dir, must_exist=True)
            for path in finished_dir.rglob("*")
            if path.is_file()
            and path.suffix.lower() in VIDEO_EXTENSIONS
            and path.resolve().is_relative_to(finished_dir.resolve())
        )
        metrics = []
        failures: list[dict[str, str]] = []
        limitations: set[str] = {
            "本次仅执行 FFprobe 与 PySceneDetect 确定性分析，未调用远程视觉分析"
        }
        for path in paths:
            relative_path = path.relative_to(finished_dir.resolve()).as_posix()
            video_id = stable_finished_video_id(project_id, relative_path)
            try:
                media = probe_media(path)
                boundaries, capability, video_limitations = detect_video_segments(
                    path, media.duration_ms or 0
                )
                limitations.update(video_limitations)
                metric = build_finished_video_metrics(
                    video_id, content_type, media, boundaries, capability
                )
                _write(
                    "finished_video_metrics",
                    {
                        "id": video_id,
                        "project_id": project_id,
                        "relative_path": relative_path,
                        **metric.model_dump(mode="json"),
                    },
                )
                metrics.append(metric)
            except Exception as error:
                safe_error = _safe_error_message(error)
                failures.append(
                    {
                        "video_id": video_id,
                        "relative_path": relative_path,
                        "error": safe_error,
                    }
                )
                if "镜头检测" in safe_error or "PySceneDetect" in safe_error:
                    limitations.add(safe_error)

        report = FinishedVideoReport(
            id=project_id,
            project_id=project_id,
            content_type=content_type.strip(),
            total=len(paths),
            analyzed=len(metrics),
            failed=len(failures),
            metrics=metrics,
            failures=failures,
            limitations=sorted(limitations),
            updated_at=_now(),
        )
        payload = report.model_dump(mode="json")
        _write("finished_video_reports", payload)
        return (
            f"历史成片分析完成，生成 {len(metrics)} 条可信指标，失败 {len(failures)} 个",
            payload,
        )

    return _submit_task(task, operation)


@mcp.tool()
def project_get_finished_video_report(project_id: str) -> dict:
    """读取项目最近一次历史成片确定性分析报告。

    参数:
        project_id: 待读取历史成片报告的项目 ID。

    返回:
        当前项目最近一次历史成片分析报告。

    异常:
        ValueError: 项目、授权、报告归属或指标记录被篡改时抛出。
        OSError: 项目或报告无法读取时抛出。
    """
    _authorized_project(project_id)
    report = FinishedVideoReport.model_validate(
        _read("finished_video_reports", project_id)
    )
    if report.id != project_id or report.project_id != project_id:
        raise ValueError(f"历史成片分析报告归属已被篡改: {project_id}")
    for metric in report.metrics:
        stored = _read("finished_video_metrics", metric.video_id)
        relative_path = stored.get("relative_path")
        expected = metric.model_dump(mode="json")
        if (
            stored.get("id") != metric.video_id
            or stored.get("project_id") != project_id
            or not isinstance(relative_path, str)
            or stable_finished_video_id(project_id, relative_path) != metric.video_id
            or any(stored.get(key) != value for key, value in expected.items())
        ):
            raise ValueError(f"历史成片指标记录已被篡改: {metric.video_id}")
    return report.model_dump(mode="json")


@mcp.tool()
def project_get_material_analysis_status(
    project_id: str,
    enable_transcription: bool = True,
    enable_vision: bool = False,
) -> dict:
    """汇总项目逐素材分析状态和可复用缓存情况。

    参数:
        project_id: 待查询的项目 ID。
        enable_transcription: 预期分析是否启用语音转录。
        enable_vision: 预期分析是否启用视觉分析。

    返回:
        包含项目汇总、逐素材状态、转录数量和缓存命中的字典。

    异常:
        ValueError: 项目、授权或素材扫描索引不存在或被篡改时抛出。
        OSError: 项目或分析记录无法读取时抛出。
    """
    _authorized_project(project_id)
    index = _read("materials", project_id)
    signature = _analysis_signature(enable_transcription, enable_vision)
    materials: list[dict] = []
    summary = {
        "total": 0,
        "needs_analysis": 0,
        "cached": 0,
        "completed": 0,
        "partial": 0,
        "failed": 0,
        "duration_ms": 0,
    }
    for material in index["materials"]:
        if Path(material["path"]).suffix.lower() not in VIDEO_EXTENSIONS or not any(
            stream["type"] == "video" for stream in material["streams"]
        ):
            continue
        content_sha256 = material.get("content_sha256")
        analysis = None
        try:
            analysis = MaterialAnalysis.model_validate(
                _read("material_analyses", material["id"])
            )
        except ValueError:
            pass
        cache = None
        if content_sha256:
            cache_id = build_analysis_cache_id(content_sha256, signature)
            try:
                cache = _read("content_analysis_caches", cache_id)
            except ValueError:
                pass
        if (
            analysis is not None
            and analysis.content_sha256 == content_sha256
            and analysis.analysis_signature == signature
        ):
            status = analysis.status.value
            capabilities = analysis.capabilities
            cache_hit = analysis.cache_hit
            failures = analysis.failures
            try:
                transcript = _read("material_transcripts", material["id"])
                span_count = len(transcript.get("spans", []))
            except ValueError:
                span_count = 0
        elif cache is not None and cache.get("status") == "completed":
            status = "cached"
            capabilities = [
                AnalysisCapabilityState.model_validate(item)
                for item in cache.get("capabilities", [])
            ]
            cache_hit = True
            failures = cache.get("failures", [])
            span_count = len(cache.get("transcript_spans", []))
        else:
            status = "needs_analysis"
            capabilities = []
            cache_hit = False
            failures = []
            span_count = 0
        transcription = next(
            (
                state.status.value
                for state in capabilities
                if state.capability == AnalysisCapability.TRANSCRIPTION
            ),
            "pending" if enable_transcription else "disabled",
        )
        duration_ms = material.get("duration_ms") or 0
        item = {
            "material_id": material["id"],
            "relative_path": material["relative_path"],
            "duration_ms": duration_ms,
            "content_sha256": content_sha256,
            "status": status,
            "transcription_status": transcription,
            "sentence_or_span_count": span_count,
            "cache_hit": cache_hit,
            "analysis_signature": signature,
            "failures": failures,
        }
        materials.append(item)
        summary["total"] += 1
        summary["duration_ms"] += duration_ms
        summary[status] += 1
    return {
        "id": project_id,
        "project_id": project_id,
        "analysis_signature": signature,
        "summary": summary,
        "materials": materials,
        "updated_at": index["updated_at"],
    }


@mcp.tool()
def project_get_material_transcripts(project_id: str) -> dict:
    """读取项目素材的自动识别原文和当前人工校正结果。

    参数:
        project_id: 待读取逐句转录的项目 ID。

    返回:
        包含素材相对路径、时长和逐句原文、校正文案及选用偏好的字典。

    异常:
        ValueError: 项目、素材索引或转录记录归属不可信时抛出。
        OSError: 项目、素材或转录记录无法读取时抛出。
    """
    project = _authorized_project(project_id)
    index = _read("materials", project_id)
    materials = []
    for material in index["materials"]:
        if Path(material["path"]).suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        try:
            transcript = _read("material_transcripts", material["id"])
        except ValueError:
            spans = []
        else:
            if (
                transcript.get("id") != material["id"]
                or transcript.get("material_id") != material["id"]
                or transcript.get("project_id") != project["id"]
            ):
                raise ValueError(f"素材转录记录归属已被篡改: {material['id']}")
            spans = transcript.get("spans", [])
        corrections = _read_transcript_corrections(project_id, material["id"])
        correction_by_index = {
            item["span_index"]: item for item in corrections.get("items", [])
        }
        material_spans = []
        for span_index, raw_span in enumerate(spans):
            span = TranscriptSpan.model_validate(raw_span)
            correction = correction_by_index.get(span_index)
            valid_correction = correction if _correction_matches_span(correction, span) else None
            corrected_text = (
                valid_correction.get("corrected_text") if valid_correction else None
            )
            preference = (
                valid_correction.get("selection_preference", "normal")
                if valid_correction
                else "normal"
            )
            material_spans.append(
                {
                    "span_index": span_index,
                    "start_ms": span.start_ms,
                    "end_ms": span.end_ms,
                    "original_text": span.text,
                    "text": corrected_text or span.text,
                    "corrected_text": corrected_text,
                    "selection_preference": preference,
                    "manually_corrected": bool(corrected_text),
                }
            )
        materials.append(
            {
                "material_id": material["id"],
                "relative_path": material["relative_path"],
                "duration_ms": material.get("duration_ms") or 0,
                "spans": material_spans,
            }
        )
    return {"project_id": project_id, "materials": materials, "updated_at": _now()}


@mcp.tool()
def project_update_transcript_span(
    project_id: str,
    material_id: str,
    span_index: int,
    corrected_text: str | None = None,
    selection_preference: str = "normal",
) -> dict:
    """保存或恢复单句人工校正，并设置后续选段偏好。

    参数:
        project_id: 转录所属项目 ID。
        material_id: 待修改素材 ID。
        span_index: 自动识别跨度在素材内的零基索引。
        corrected_text: 人工校正文案；为空表示恢复自动识别原文。
        selection_preference: 选段偏好，支持 normal、preferred 和 excluded。

    返回:
        保存后的单句原文、当前文案、人工校正状态和选段偏好。

    异常:
        ValueError: 项目归属、句子索引、校正文案或选段偏好不合法时抛出。
        OSError: 转录或校正记录无法读写时抛出。
    """
    _authorized_project(project_id)
    if isinstance(span_index, bool) or not isinstance(span_index, int) or span_index < 0:
        raise ValueError("span_index 必须是非负整数")
    if selection_preference not in {"normal", "preferred", "excluded"}:
        raise ValueError("selection_preference 必须是 normal、preferred 或 excluded")
    normalized_text = corrected_text.strip() if isinstance(corrected_text, str) else None
    if corrected_text is not None and not normalized_text:
        normalized_text = None
    if normalized_text is not None and len(normalized_text) > 500:
        raise ValueError("单句校正文案不能超过500个字符")
    index = _read("materials", project_id)
    material = next(
        (item for item in index["materials"] if item.get("id") == material_id),
        None,
    )
    if material is None:
        raise ValueError(f"素材不属于当前项目: {material_id}")
    transcript = _read("material_transcripts", material_id)
    if (
        transcript.get("id") != material_id
        or transcript.get("material_id") != material_id
        or transcript.get("project_id") != project_id
    ):
        raise ValueError(f"素材转录记录归属已被篡改: {material_id}")
    spans = [TranscriptSpan.model_validate(item) for item in transcript.get("spans", [])]
    if span_index >= len(spans):
        raise ValueError(f"逐句转录索引不存在: {span_index}")
    span = spans[span_index]
    record = _read_transcript_corrections(project_id, material_id)
    items = [item for item in record.get("items", []) if item.get("span_index") != span_index]
    if normalized_text is not None or selection_preference != "normal":
        items.append(
            {
                "span_index": span_index,
                "start_ms": span.start_ms,
                "end_ms": span.end_ms,
                "original_text": span.text,
                "corrected_text": normalized_text,
                "selection_preference": selection_preference,
                "updated_at": _now(),
            }
        )
    record.update(items=sorted(items, key=lambda item: item["span_index"]), updated_at=_now())
    _write("transcript_corrections", record)
    return {
        "material_id": material_id,
        "span_index": span_index,
        "start_ms": span.start_ms,
        "end_ms": span.end_ms,
        "original_text": span.text,
        "text": normalized_text or span.text,
        "corrected_text": normalized_text,
        "selection_preference": selection_preference,
        "manually_corrected": bool(normalized_text),
    }


@mcp.tool()
def project_learn_style(
    project_id: str, content_type: str, profile_id: str = "default"
) -> dict:
    """从当前项目可信历史成片指标学习并持久化新画像版本。

    参数:
        project_id: 待学习风格的项目 ID。
        content_type: 需要隔离学习的内容类型。
        profile_id: 项目内稳定画像 ID。

    返回:
        新建且不可变的风格画像版本。

    异常:
        ValueError: 参数为空、项目或指标被篡改、没有指标或画像冲突时抛出。
    """
    _authorized_project(project_id)
    content_type, profile_id = content_type.strip(), profile_id.strip()
    if not content_type or not profile_id:
        raise ValueError("内容类型和画像 ID 不能为空")
    pointer_id = _style_pointer_id(project_id, profile_id)
    pointers = [
        item for item in _list_records("style_profiles") if item.get("id") == pointer_id
    ]
    version = 1
    if pointers:
        pointer = _style_pointer(project_id, profile_id)
        if pointer.get("content_type") != content_type:
            raise ValueError("同一画像 ID 不能混用不同内容类型")
        current = _style_version(project_id, profile_id, pointer["current_version_id"])
        if current.version != pointer[
            "current_version"
        ] or current.content_type != pointer.get("content_type"):
            raise ValueError(f"风格画像当前指针已被篡改: {profile_id}")
        version = current.version + 1
    profile = learn_style_profile(
        project_id,
        content_type,
        _finished_metrics(project_id, content_type),
        profile_id,
        version,
    )
    return _persist_style_profile(profile)


@mcp.tool()
def style_get(
    project_id: str, profile_id: str = "default", version: int | None = None
) -> dict:
    """读取当前项目指定或当前风格画像版本。

    参数:
        project_id: 画像所属项目 ID。
        profile_id: 项目内稳定画像 ID。
        version: 可选的指定版本号；省略时读取当前版本。

    返回:
        通过归属和证据校验的不可变画像版本。

    异常:
        ValueError: 项目、指针、版本或证据不存在或被篡改时抛出。
    """
    _authorized_project(project_id)
    profile_id = profile_id.strip()
    if not profile_id:
        raise ValueError("画像 ID 不能为空")
    if version is not None:
        profile = _style_version_by_number(project_id, profile_id, version)
    else:
        pointer = _style_pointer(project_id, profile_id)
        profile = _style_version(project_id, profile_id, pointer["current_version_id"])
        if profile.version != pointer[
            "current_version"
        ] or profile.content_type != pointer.get("content_type"):
            raise ValueError(f"风格画像当前指针已被篡改: {profile_id}")
    return profile.model_dump(mode="json")


@mcp.tool()
def style_list(project_id: str) -> dict:
    """列出当前项目全部风格画像的当前版本摘要。

    参数:
        project_id: 待列出画像的项目 ID。

    返回:
        仅包含当前项目画像摘要的字典。

    异常:
        ValueError: 项目、画像指针或当前版本被篡改时抛出。
    """
    _authorized_project(project_id)
    profiles = []
    for pointer in _list_records("style_profiles"):
        if pointer.get("project_id") != project_id:
            continue
        profile_id = pointer.get("profile_id")
        if not isinstance(profile_id, str):
            raise ValueError("风格画像当前指针已被篡改")
        trusted = _style_pointer(project_id, profile_id)
        profile = _style_version(project_id, profile_id, trusted["current_version_id"])
        if profile.version != trusted[
            "current_version"
        ] or profile.content_type != trusted.get("content_type"):
            raise ValueError(f"风格画像当前指针已被篡改: {profile_id}")
        profiles.append(
            {
                "profile_id": profile.profile_id,
                "content_type": profile.content_type,
                "current_version": profile.version,
                "current_version_id": profile.id,
                "source_video_count": len(profile.source_video_ids),
            }
        )
    return {
        "project_id": project_id,
        "profiles": sorted(profiles, key=lambda item: item["profile_id"]),
    }


@mcp.tool()
def style_revise(
    project_id: str,
    profile_id: str,
    dimension: str,
    value: dict | None = None,
    disabled: bool = False,
) -> dict:
    """基于当前画像创建用户修订的不可变新版本。

    参数:
        project_id: 画像所属项目 ID。
        profile_id: 项目内稳定画像 ID。
        dimension: 待修订的已知风格维度。
        value: 可选的新规则结构化值。
        disabled: 是否禁用指定规则。

    返回:
        新建且成为当前版本的修订画像。

    异常:
        ValueError: 项目、画像、维度或修订参数无效，或记录被篡改时抛出。
    """
    _authorized_project(project_id)
    profile_id = profile_id.strip()
    if not profile_id:
        raise ValueError("画像 ID 不能为空")
    try:
        trusted_dimension = StyleDimension(dimension)
    except ValueError as error:
        raise ValueError(f"未知风格维度: {dimension}") from error
    pointer = _style_pointer(project_id, profile_id)
    current = _style_version(project_id, profile_id, pointer["current_version_id"])
    if current.version != pointer[
        "current_version"
    ] or current.content_type != pointer.get("content_type"):
        raise ValueError(f"风格画像当前指针已被篡改: {profile_id}")
    return _persist_style_profile(
        revise_style_profile(current, trusted_dimension, value=value, disabled=disabled)
    )


@mcp.tool()
def material_search(project_id: str, query: str, limit: int = 20) -> dict:
    """在当前项目的可信素材片段中执行关键词检索。

    参数:
        project_id: 待检索素材所属项目 ID。
        query: 用户的自然语言检索需求。
        limit: 最多返回的片段数量。

    返回:
        仅包含安全片段字段、检索证据和能力限制说明的结果。

    异常:
        ValueError: 项目、素材索引或片段记录被篡改，或返回数量无效时抛出。
        OSError: 项目、素材索引或片段记录无法读取时抛出。
    """
    project = _authorized_project(project_id)
    if limit <= 0:
        raise ValueError("limit 必须大于零")
    material_index = _read("materials", project_id)
    if material_index.get("id") != project_id:
        raise ValueError(f"素材索引归属已被篡改: {project_id}")

    materials_dir = Path(project["materials_dir"])
    materials: dict[str, dict] = {}
    for material in material_index.get("materials", []):
        material_id = material.get("id")
        relative_path = material.get("relative_path")
        duration_ms = material.get("duration_ms")
        if (
            not isinstance(material_id, str)
            or material_id in materials
            or not isinstance(relative_path, str)
            or not isinstance(duration_ms, int)
            or duration_ms < 0
        ):
            raise ValueError(f"素材索引记录已被篡改: {project_id}")
        source = _require_within(
            Path(material.get("path", "")), materials_dir, must_exist=True
        )
        expected_source = _require_within(materials_dir / relative_path, materials_dir)
        if source != expected_source or material_id != _material_id(
            project_id, relative_path
        ):
            raise ValueError(f"素材索引记录已被篡改: {material_id}")
        materials[material_id] = material

    segments = _trusted_project_segments(project_id, list(materials.values()))

    limitation = "当前仅支持基于转录、视觉摘要、标签和素材相对路径的确定性关键词检索"
    ranked = search_segments(
        segments,
        {
            material_id: material["relative_path"]
            for material_id, material in materials.items()
        },
        query,
    )
    results = [
        {
            "segment_id": item["segment"]["id"],
            "material_id": item["segment"]["material_id"],
            "relative_path": materials[item["segment"]["material_id"]]["relative_path"],
            "start_ms": item["segment"]["start_ms"],
            "end_ms": item["segment"]["end_ms"],
            "score": item["score"],
            "selection_reason": item["selection_reason"],
            "matched_keywords": item["matched_keywords"],
        }
        for item in ranked[:limit]
    ]
    if not results:
        limitation += "；当前项目没有可检索的素材片段"
    return {"results": results, "limitation": limitation}


def _trusted_project_segments(project_id: str, materials: list[dict]) -> list[dict]:
    """读取并校验当前项目可用于检索或创建剪辑的可信片段。

    参数:
        project_id: 当前项目 ID。
        materials: 当前项目素材索引中的可信素材记录。

    返回:
        通过项目归属、素材归属、稳定 ID 和时间边界校验的片段记录。

    异常:
        ValueError: 当前项目片段记录被篡改或引用无效素材时抛出。
    """
    material_by_id = {material["id"]: material for material in materials}
    trusted = []
    for record in _list_records("material_segments"):
        # 跨项目片段不是当前项目的可信输入，必须直接隔离。
        if record.get("project_id") != project_id:
            continue
        try:
            segment = MaterialSegment.model_validate(record)
        except ValueError as error:
            raise ValueError(f"当前项目片段记录已被篡改: {record.get('id')}") from error
        material = material_by_id.get(segment.material_id)
        duration_ms = material.get("duration_ms") if material else None
        expected_id = stable_segment_id(
            segment.material_id, segment.index, segment.start_ms, segment.end_ms
        )
        if (
            material is None
            or segment.id != expected_id
            or not isinstance(duration_ms, int)
            or segment.end_ms > duration_ms
        ):
            raise ValueError(f"当前项目片段记录已被篡改: {segment.id}")
        trusted.append(segment.model_dump(mode="json"))
    return trusted


@mcp.tool()
def edit_create(
    project_id: str,
    requirement: str,
    max_clip_duration_ms: int = 5000,
    style_id: str | None = None,
    style_version: int | None = None,
) -> dict:
    """根据需求感知选材结果建立确定性的基础粗剪时间线。

    参数:
        project_id: 剪辑所属项目 ID。
        requirement: 用户的自然语言剪辑需求，用于对素材进行语义或关键词排序。
        max_clip_duration_ms: 每个视频片段采用的最大时长，单位为毫秒。
        style_id: 可选的当前项目风格画像 ID。
        style_version: 可选的不可变风格画像版本号，仅能与 style_id 同时指定。

    返回:
        新建剪辑记录及其时间线。

    异常:
        ValueError: 项目未扫描、素材或画像越权、记录被篡改、无可用视频或参数无效时抛出。
        OSError: 项目、素材索引或剪辑记录无法读写时抛出。
    """
    project = _authorized_project(project_id)
    if max_clip_duration_ms <= 0:
        raise ValueError("max_clip_duration_ms 必须大于零")
    if style_id is None and style_version is not None:
        raise ValueError("style_version 只能与 style_id 同时指定")
    material_index = _read("materials", project_id)
    if material_index.get("id") != project_id:
        raise ValueError(f"素材索引项目归属已被篡改: {project_id}")
    videos = [
        item
        for item in material_index["materials"]
        if Path(item["path"]).suffix.lower() in VIDEO_EXTENSIONS
        and any(stream["type"] == "video" for stream in item["streams"])
    ]
    if not videos:
        raise ValueError("项目中没有可用视频素材")
    materials_dir = Path(project["materials_dir"])
    material_by_id, relative_paths = {}, {}
    for material in videos:
        source = _require_within(Path(material["path"]), materials_dir, must_exist=True)
        relative_path = source.relative_to(materials_dir.resolve()).as_posix()
        material_id = material.get("id")
        if (
            not isinstance(material_id, str)
            or material_id in material_by_id
            or material.get("relative_path") != relative_path
            or material_id != _material_id(project_id, relative_path)
        ):
            raise ValueError(f"素材索引记录已被篡改: {material_id}")
        material_by_id[material_id] = material
        relative_paths[material_id] = relative_path
    segments = _trusted_project_segments(project_id, videos)
    clips, evidence, start = [], [], 0
    if segments:
        selections = search_segments(segments, relative_paths, requirement)
        selection_method = "segment_search"
        fallback_reason = None
        limitations = ["使用当前项目可信 material_segments 进行片段检索排序"]
    else:
        try:
            gateway, model_denial = _create_model_gateway()
            selection = select_materials_with_fallback(videos, requirement, gateway)
            if model_denial is not None:
                selection["fallback_reason"] = model_denial
        except Exception as error:
            selection = select_materials_with_fallback(videos, requirement, None)
            selection["fallback_reason"] = (
                f"{type(error).__name__}: {_safe_error_message(error)}"
            )
        selections = selection["selections"]
        selection_method = selection["selection_method"]
        fallback_reason = selection["fallback_reason"]
        limitations = ["当前项目无可信 material_segments，降级为整素材选材"]

    first_material_id = (
        selections[0]["segment"]["material_id"]
        if segments
        else selections[0]["material"]["id"]
    )
    first_video_stream = next(
        stream
        for stream in material_by_id[first_material_id]["streams"]
        if stream["type"] == "video"
    )
    width, height = (
        first_video_stream.get("width") or 1920,
        first_video_stream.get("height") or 1080,
    )
    available_durations = [
        (
            selected["segment"]["end_ms"] - selected["segment"]["start_ms"]
            if selected.get("segment")
            else selected["material"]["duration_ms"]
        )
        for selected in selections
    ]
    profile = None
    if style_id is not None:
        if style_version is None:
            pointer = _style_pointer(project_id, style_id)
            profile = _style_version(
                project_id, style_id, pointer["current_version_id"]
            )
            if profile.version != pointer[
                "current_version"
            ] or profile.content_type != pointer.get("content_type"):
                raise ValueError(f"风格画像当前指针已被篡改: {style_id}")
        else:
            profile = _style_version_by_number(project_id, style_id, style_version)
    plan = (
        apply_style_profile(
            profile,
            width,
            height,
            max_clip_duration_ms,
            candidate_clip_count=len(selections),
            candidate_total_duration_ms=sum(available_durations),
        )
        if profile
        else None
    )
    if plan:
        width, height = plan.canvas_width, plan.canvas_height

    for selected, available_duration in zip(selections, available_durations):
        if available_duration <= 0:
            continue
        segment = selected.get("segment")
        material = (
            material_by_id[segment["material_id"]] if segment else selected["material"]
        )
        material_id = material["id"]
        source = _require_within(Path(material["path"]), materials_dir, must_exist=True)
        source_start_ms = segment["start_ms"] if segment else 0
        planned_duration = (
            plan.opening_clip_duration_ms
            if plan and start < 3000
            else plan.regular_clip_duration_ms
            if plan
            else max_clip_duration_ms
        )
        remaining = (
            plan.target_duration_ms - start
            if plan and plan.target_duration_ms is not None
            else None
        )
        if remaining is not None and remaining <= 0:
            break
        duration = min(
            available_duration,
            planned_duration,
            remaining if remaining is not None else planned_duration,
        )
        index = len(clips)
        clips.append(
            Clip(
                id=f"clip-{index + 1}",
                source=source,
                source_start_ms=source_start_ms,
                timeline_start_ms=start,
                duration_ms=duration,
                include_source_audio=any(
                    stream["type"] == "audio" for stream in material["streams"]
                ),
            )
        )
        start += duration
        item_evidence = {
            "candidate_type": "segment" if segment else "material",
            "material_id": material_id,
            "relative_path": relative_paths[material_id],
            "score": selected["score"],
            "selection_reason": selected["selection_reason"],
            "matched_keywords": selected["matched_keywords"],
        }
        if segment:
            item_evidence.update(
                segment_id=segment["id"],
                start_ms=segment["start_ms"],
                end_ms=segment["end_ms"],
            )
        elif "candidate_id" in selected:
            item_evidence["candidate_id"] = selected["candidate_id"]
        evidence.append(item_evidence)
    timeline = Timeline(
        id=f"timeline_{uuid4().hex}",
        canvas=Canvas(width=width, height=height, fps=30),
        tracks=[Track(id="video-main", type=TrackType.VIDEO, clips=clips)],
    )
    edit = {
        "id": f"edit_{uuid4().hex}",
        "project_id": project_id,
        "requirement": requirement,
        "selection_method": selection_method,
        "fallback_reason": fallback_reason,
        "selection_evidence": evidence,
        "limitations": limitations,
        "style_application": (
            {
                "profile_id": profile.profile_id,
                "version": profile.version,
                "version_id": profile.id,
                "applied_rules": [
                    item.model_dump(mode="json") for item in plan.applied_rules
                ],
                "skipped_rules": [
                    item.model_dump(mode="json") for item in plan.skipped_rules
                ],
                "plan": plan.model_dump(mode="json"),
            }
            if profile and plan
            else None
        ),
        "timeline": timeline.model_dump(mode="json"),
        "created_at": _now(),
        "updated_at": _now(),
    }
    _write("edit_authorizations", {"id": edit["id"], "project_id": project_id})
    return _write("edits", edit)


def _model_logical_plan(
    passages: list[SpeechPassage],
    requirement: str,
    target_duration_ms: int,
    gateway: OpenAICompatibleModelGateway,
    previous_passage_ids: list[str] | None = None,
    variation_index: int = 0,
) -> LogicalEditPlan:
    """使用严格模型协议构建并再次校验逻辑口播计划。

    参数:
        passages: 已完成完整句保护的可信候选。
        requirement: 用户的自然语言成片需求。
        target_duration_ms: 目标成片时长，单位毫秒。
        gateway: 已授权的 OpenAI-compatible 模型网关。
        previous_passage_ids: 上一版方案已选择的可信候选ID。
        variation_index: 从零开始的方案序号。

    返回:
        仅引用可信候选且通过本地硬约束校验的逻辑计划。

    异常:
        ValueError: 模型选择复用句子、首段依赖上文或总时长非法时抛出。
        ModelGatewayError: 模型请求或结构化结果不符合协议时抛出。
    """
    deduplicated = deduplicate_passages(passages)
    _emit_agent_progress(
        "selection",
        "正在清理重复候选",
        f"{len(passages)} 个原始段落去重后保留 {len(deduplicated.passages)} 个候选",
    )
    passage_by_id = {item.id: item for item in deduplicated.passages}
    candidates = [
        {
            "id": item.id,
            "text": item.text,
            "duration_ms": item.duration_ms,
                "leading_context_dependency": item.leading_context_dependency,
                "material_id": item.material_id,
        }
        for item in deduplicated.passages
    ]
    progress_callback = _AGENT_PROGRESS.get()
    if progress_callback is None:
        result = gateway.plan_narrative(
            requirement,
            target_duration_ms,
            candidates,
            previous_passage_ids=previous_passage_ids,
            variation_index=variation_index,
        )
    else:
        # 只有桌面增量协议安装了接收函数时才请求SSE，保持MCP和测试替身兼容。
        result = gateway.plan_narrative(
            requirement,
            target_duration_ms,
            candidates,
            previous_passage_ids=previous_passage_ids,
            variation_index=variation_index,
            progress_callback=progress_callback,
        )
    selected = [passage_by_id[item["passage_id"]] for item in result["slots"]]
    _emit_agent_progress(
        "selection",
        "正在校验AI选段",
        f"AI选择了 {len(selected)} 个完整句段落，正在检查重复和上下文依赖",
    )
    validate_passage_sequence(selected)
    validate_source_diversity(selected, list(deduplicated.passages))
    actual_duration_ms = sum(item.duration_ms for item in selected)
    limitations = []
    if actual_duration_ms > target_duration_ms:
        limitations.append("为保护完整句，实际时长超过目标时长")
    return LogicalEditPlan(
        requirement=requirement,
        target_duration_ms=target_duration_ms,
        actual_duration_ms=actual_duration_ms,
        slots=tuple(
            NarrativeSlot(
                role=NarrativeRole(item["role"]),
                passage_id=item["passage_id"],
                reason=item["reason"],
            )
            for item in result["slots"]
        ),
        deduplication_groups=deduplicated.groups,
        missing_roles=tuple(NarrativeRole(item) for item in result["missing_roles"]),
        reshoot_suggestions=tuple(result["reshoot_suggestions"]),
        limitations=tuple(limitations),
    )


def _read_transcript_corrections(project_id: str, material_id: str) -> dict:
    """读取素材人工校正记录，不存在时返回可直接写入的空记录。

    参数:
        project_id: 校正记录所属项目 ID。
        material_id: 校正记录所属素材 ID。

    返回:
        归属已校验的人工校正记录。

    异常:
        ValueError: 已有记录归属与请求不一致时抛出。
    """
    try:
        record = _read("transcript_corrections", material_id)
    except ValueError:
        return {
            "id": material_id,
            "project_id": project_id,
            "material_id": material_id,
            "items": [],
            "updated_at": _now(),
        }
    if (
        record.get("id") != material_id
        or record.get("project_id") != project_id
        or record.get("material_id") != material_id
    ):
        raise ValueError(f"素材人工校正记录归属已被篡改: {material_id}")
    return record


def _correction_matches_span(correction: object, span: TranscriptSpan) -> bool:
    """判断人工校正记录是否仍对应当前自动识别时间跨度。

    参数:
        correction: 可选的人工校正字典。
        span: 当前自动识别跨度。

    返回:
        时间边界一致且结构合法时返回 True。
    """
    return bool(
        isinstance(correction, dict)
        and correction.get("start_ms") == span.start_ms
        and correction.get("end_ms") == span.end_ms
    )


def _apply_transcript_corrections(
    project_id: str, material_id: str, spans: list[TranscriptSpan]
) -> list[TranscriptSpan]:
    """把当前项目人工校正覆盖到可信自动转录，并移除禁止使用的句子。

    参数:
        project_id: 转录所属项目 ID。
        material_id: 转录所属素材 ID。
        spans: 已完成时间边界校验的自动识别跨度。

    返回:
        应用人工文案和禁止使用偏好后的可信转录跨度。

    异常:
        ValueError: 人工校正记录归属不可信时抛出。
    """
    record = _read_transcript_corrections(project_id, material_id)
    correction_by_index = {
        item["span_index"]: item
        for item in record.get("items", [])
        if isinstance(item, dict) and isinstance(item.get("span_index"), int)
    }
    result = []
    for span_index, span in enumerate(spans):
        correction = correction_by_index.get(span_index)
        if not _correction_matches_span(correction, span):
            result.append(span)
            continue
        if correction.get("selection_preference") == "excluded":
            continue
        corrected_text = correction.get("corrected_text")
        result.append(
            span.model_copy(update={"text": corrected_text})
            if isinstance(corrected_text, str) and corrected_text.strip()
            else span
        )
    return result


def _trusted_transcript_spans(
    record: dict, duration_ms: object, material_id: str
) -> list[TranscriptSpan]:
    """校验逐句转录边界，并吸收或丢弃识别器产生的轻微媒体尾差。

    参数:
        record: 已通过项目和素材归属校验的转录记录。
        duration_ms: 媒体探测得到的总时长，单位毫秒。
        material_id: 用于错误定位的素材 ID。

    返回:
        时间范围可信且不超过媒体结尾的转录片段。

    异常:
        ValueError: 媒体时长无效，或转录边界明显超出媒体范围时抛出。
    """
    if not isinstance(duration_ms, int) or duration_ms <= 0:
        raise ValueError(f"素材转录时间范围不可信: {material_id}")
    spans = [TranscriptSpan.model_validate(item) for item in record.get("spans", [])]
    bounded = []
    for span in spans:
        # Whisper 偶尔会在容器结尾后生成一条数秒尾句；完全越界且幅度较小时安全丢弃。
        if span.start_ms >= duration_ms:
            if span.end_ms <= duration_ms + _TRANSCRIPT_TAIL_DISCARD_MS:
                continue
            raise ValueError(f"素材转录时间范围不可信: {material_id}")
        # 与真实媒体仍有重叠的分段只允许毫秒级尾差，避免掩盖损坏或篡改边界。
        if span.end_ms > duration_ms + _TRANSCRIPT_END_CLAMP_MS:
            raise ValueError(f"素材转录时间范围不可信: {material_id}")
        bounded.append(
            span.model_copy(update={"end_ms": min(span.end_ms, duration_ms)})
        )
    return bounded


@mcp.tool()
def edit_plan_logical(
    project_id: str,
    requirement: str,
    target_duration_ms: int = 60000,
    max_passage_duration_ms: int = 15000,
    require_model: bool | None = None,
    previous_plan_id: str | None = None,
    selected_material_ids: list[str] | None = None,
) -> dict:
    """根据完整转录生成可确认的AI或规则叙事方案，但不创建剪辑。

    参数:
        project_id: 叙事方案所属项目 ID。
        requirement: 用户的自然语言成片需求。
        target_duration_ms: 目标成片时长，单位毫秒；完整句保护优先于目标时长。
        max_passage_duration_ms: 单个候选自然段的最大源时间跨度，单位毫秒。
        require_model: 是否强制使用AI；为空时读取桌面模型策略。
        previous_plan_id: 需要生成不同备选方案时引用的上一版方案ID。
        selected_material_ids: 本次创作允许使用的素材ID；为空时使用项目全部视频。

    返回:
        包含规划方式、叙事槽位、原文、理由和限制的待确认方案。

    异常:
        ValueError: 项目、转录、模型策略或叙事结果不可信时抛出。
        OSError: 项目、转录或方案记录无法读写时抛出。
    """
    project, _, _, sentences, passages = _load_logical_context(
        project_id,
        requirement,
        target_duration_ms,
        max_passage_duration_ms,
        selected_material_ids,
    )
    _emit_agent_progress(
        "narrative",
        "已建立可信候选集",
        f"从 {len(sentences)} 个完整句构建了 {len(passages)} 个候选段落",
    )
    candidate_fingerprint = _logical_candidate_fingerprint(passages)
    previous_passage_ids: list[str] = []
    variation_index = 0
    if previous_plan_id is not None:
        previous = _read("narrative_plans", previous_plan_id)
        if previous.get("project_id") != project_id:
            raise ValueError("上一版叙事方案不属于当前项目")
        if previous.get("candidate_fingerprint") != candidate_fingerprint:
            raise ValueError("上一版叙事方案的素材转录已经变化")
        previous_passage_ids = [
            item["passage_id"] for item in previous.get("slots", [])
        ]
        previous_variation = previous.get("variation_index", 0)
        if (
            isinstance(previous_variation, bool)
            or not isinstance(previous_variation, int)
            or previous_variation < 0
        ):
            raise ValueError("上一版叙事方案的备选序号不可信")
        variation_index = previous_variation + 1
    plan, planning_method, fallback_reason, model_call = _build_logical_plan(
        passages,
        requirement.strip(),
        target_duration_ms,
        require_model,
        project_id=project_id,
        previous_passage_ids=previous_passage_ids,
        variation_index=variation_index,
    )
    _emit_agent_progress(
        "narrative",
        "叙事方案已通过本地校验",
        f"已生成 {len(plan.slots)} 个叙事槽位，预计成片 {plan.actual_duration_ms / 1000:.1f} 秒",
    )
    passage_by_id = {item.id: item for item in passages}
    slots = []
    for slot in plan.slots:
        passage = passage_by_id[slot.passage_id]
        slots.append(
            {
                "role": slot.role.value,
                "passage_id": passage.id,
                "reason": slot.reason,
                "text": passage.text,
                "material_id": passage.material_id,
                "start_ms": passage.start_ms,
                "end_ms": passage.end_ms,
                "duration_ms": passage.duration_ms,
                "sentence_count": len(passage.sentence_ids),
            }
        )
    selected_passage_ids = [item["passage_id"] for item in slots]
    overlap_count = len(set(selected_passage_ids) & set(previous_passage_ids))
    overlap_ratio = (
        overlap_count / len(selected_passage_ids) if selected_passage_ids else 0.0
    )
    limitations = list(plan.limitations)
    if variation_index > 0 and overlap_ratio > 0.5:
        limitations.append(
            f"可替换候选不足，与上一版片段重合率为 {overlap_ratio:.0%}"
        )
    record = {
        "id": f"narrative_{uuid4().hex}",
        "project_id": project["id"],
        "status": "awaiting_confirmation",
        "requirement": requirement.strip(),
        "target_duration_ms": target_duration_ms,
        "actual_duration_ms": plan.actual_duration_ms,
        "max_passage_duration_ms": max_passage_duration_ms,
        "planning_method": planning_method,
        "fallback_reason": fallback_reason,
        "previous_plan_id": previous_plan_id,
        "selected_material_ids": selected_material_ids,
        "variation_index": variation_index,
        "previous_passage_ids": previous_passage_ids,
        "overlap_count": overlap_count,
        "overlap_ratio": overlap_ratio,
        "model_call": model_call,
        "candidate_count": len(passages),
        "sentence_count": len(sentences),
        "slots": slots,
        "missing_roles": [item.value for item in plan.missing_roles],
        "reshoot_suggestions": list(plan.reshoot_suggestions),
        "limitations": limitations,
        "logical_plan": plan.model_dump(mode="json"),
        "candidate_fingerprint": candidate_fingerprint,
        "created_at": _now(),
        "updated_at": _now(),
    }
    return _write("narrative_plans", record)


@mcp.tool()
def project_suggest_creation(
    project_id: str,
    requirement: str,
    theme: str,
    target_duration_ms: int,
    narrative: str,
    selected_material_ids: list[str] | None = None,
) -> dict:
    """基于项目可信逐句转录生成主题、时长和叙事方式建议。

    参数:
        project_id: 已完成素材分析的项目ID。
        requirement: 用户当前的自然语言创作需求。
        theme: 用户当前选择或输入的主题。
        target_duration_ms: 用户当前目标时长，单位毫秒。
        narrative: 用户当前选择或输入的叙事方式。
        selected_material_ids: 本次创作允许使用的素材ID；为空时使用项目全部视频。

    返回:
        模型生成并通过严格校验的创作建议及参考候选数量。

    异常:
        ValueError: 输入、项目转录或文本模型不可用时抛出。
        ModelGatewayError: 模型调用或结构化响应校验失败时抛出。
    """
    if not theme.strip() or not narrative.strip():
        raise ValueError("主题和叙事方式不能为空")
    _, _, _, _, passages = _load_logical_context(
        project_id, requirement, target_duration_ms, 15000, selected_material_ids
    )
    gateway, denial = _create_model_gateway()
    if gateway is None:
        raise ValueError(f"AI素材建议不可用: {denial or '模型网关未配置'}")
    excerpts: list[dict] = []
    character_count = 0
    for passage in deduplicate_passages(passages).passages:
        if len(excerpts) >= 80 or character_count + len(passage.text) > 12000:
            break
        excerpts.append(
            {
                "id": passage.id,
                "text": passage.text,
                "duration_ms": passage.duration_ms,
            }
        )
        character_count += len(passage.text)
    if not excerpts:
        raise ValueError("没有可供AI建议使用的可信字幕摘录")
    started = monotonic()
    try:
        suggestion = gateway.suggest_creation(
            requirement.strip(),
            {
                "theme": theme.strip(),
                "target_duration_ms": target_duration_ms,
                "narrative": narrative.strip(),
            },
            excerpts,
        )
    except Exception as error:
        _record_model_call(
            "creation_suggestion",
            "failed",
            started,
            project_id=project_id,
            error=error,
            candidate_count=len(excerpts),
        )
        raise
    model_call = _record_model_call(
        "creation_suggestion",
        "succeeded",
        started,
        project_id=project_id,
        candidate_count=len(excerpts),
    )
    return {
        **suggestion,
        "source_candidate_count": len(excerpts),
        "model_call": model_call,
    }


@mcp.tool()
def edit_create_from_logical_plan(plan_id: str) -> dict:
    """确认持久化叙事方案后，以相同可信转录创建可编辑剪辑。

    参数:
        plan_id: 用户已经确认的叙事方案ID。

    返回:
        包含视频轨、字幕轨和选段证据的新剪辑记录。

    异常:
        ValueError: 方案不存在、已确认或候选转录发生变化时抛出。
        OSError: 项目、转录、方案或剪辑记录无法读写时抛出。
    """
    record = _read("narrative_plans", plan_id)
    project_id = record.get("project_id")
    if not isinstance(project_id, str):
        raise ValueError("叙事方案项目归属不可信")
    if record.get("status") != "awaiting_confirmation":
        raise ValueError("叙事方案已经确认或状态不可用")
    project, materials_dir, material_by_id, sentences, passages = _load_logical_context(
        project_id,
        record.get("requirement", ""),
        record.get("target_duration_ms", 0),
        record.get("max_passage_duration_ms", 0),
        record.get("selected_material_ids"),
    )
    if record.get("candidate_fingerprint") != _logical_candidate_fingerprint(passages):
        raise ValueError("素材转录在叙事确认前发生变化，请重新生成方案")
    plan = LogicalEditPlan.model_validate(record.get("logical_plan"))
    edit = _create_logical_edit_record(
        project,
        materials_dir,
        material_by_id,
        sentences,
        passages,
        plan,
        record["planning_method"],
        record.get("fallback_reason"),
        narrative_plan_id=plan_id,
    )
    record.update(status="confirmed", edit_id=edit["id"], updated_at=_now())
    _write("narrative_plans", record)
    return edit


@mcp.tool()
def edit_create_logical(
    project_id: str,
    requirement: str,
    target_duration_ms: int = 60000,
    max_passage_duration_ms: int = 15000,
    require_model: bool | None = None,
    selected_material_ids: list[str] | None = None,
) -> dict:
    """兼容旧调用，一次完成叙事规划和逻辑口播粗剪创建。

    参数:
        project_id: 剪辑所属项目 ID。
        requirement: 用户的自然语言成片需求。
        target_duration_ms: 目标成片时长，单位毫秒。
        max_passage_duration_ms: 单个候选自然段的最大源时间跨度，单位毫秒。
        require_model: 是否强制使用AI；为空时读取桌面模型策略。
        selected_material_ids: 本次创作允许使用的素材ID；为空时使用项目全部视频。

    返回:
        包含视频轨、字幕轨、叙事计划和选择证据的新剪辑记录。

    异常:
        ValueError: 项目、转录、模型策略或叙事结果不可信时抛出。
        OSError: 项目、素材或剪辑记录无法读写时抛出。
    """
    project, materials_dir, material_by_id, sentences, passages = _load_logical_context(
        project_id,
        requirement,
        target_duration_ms,
        max_passage_duration_ms,
        selected_material_ids,
    )
    plan, planning_method, fallback_reason, _ = _build_logical_plan(
        passages,
        requirement.strip(),
        target_duration_ms,
        require_model,
        project_id=project_id,
    )
    return _create_logical_edit_record(
        project,
        materials_dir,
        material_by_id,
        sentences,
        passages,
        plan,
        planning_method,
        fallback_reason,
    )


def _load_logical_context(
    project_id: str,
    requirement: str,
    target_duration_ms: int,
    max_passage_duration_ms: int,
    selected_material_ids: list[str] | None = None,
) -> tuple[dict, Path, dict[str, dict], list, list[SpeechPassage]]:
    """加载并校验逻辑口播规划所需的项目、素材、完整句和候选段落。

    参数:
        project_id: 逻辑口播所属项目ID。
        requirement: 用户自然语言需求。
        target_duration_ms: 目标成片时长，单位毫秒。
        max_passage_duration_ms: 单个候选段落最大时长，单位毫秒。
        selected_material_ids: 本次创作允许使用的素材ID；为空时使用全部视频。

    返回:
        项目、素材目录、素材索引、完整句和候选段落。

    异常:
        ValueError: 项目、参数、转录归属或时间边界不可信时抛出。
    """
    project = _authorized_project(project_id)
    if not requirement.strip():
        raise ValueError("requirement 不能为空")
    if target_duration_ms <= 0 or max_passage_duration_ms <= 0:
        raise ValueError("目标时长和候选段落时长必须大于零")
    material_index = _read("materials", project_id)
    materials_dir = Path(project["materials_dir"])
    material_by_id = {
        item["id"]: item
        for item in material_index["materials"]
        if Path(item["path"]).suffix.lower() in VIDEO_EXTENSIONS
    }
    if selected_material_ids is not None:
        if (
            not isinstance(selected_material_ids, list)
            or not selected_material_ids
            or any(
                not isinstance(material_id, str) or not material_id
                for material_id in selected_material_ids
            )
        ):
            raise ValueError("selected_material_ids 必须是非空素材ID数组")
        selected = set(selected_material_ids)
        unknown = selected - material_by_id.keys()
        if unknown:
            raise ValueError("本次创作选择包含不属于当前项目的素材")
        material_by_id = {
            material_id: material
            for material_id, material in material_by_id.items()
            if material_id in selected
        }
    sentences = []
    for material_id, material in material_by_id.items():
        try:
            record = _read("material_transcripts", material_id)
        except ValueError:
            continue
        if (
            record.get("id") != material_id
            or record.get("material_id") != material_id
            or record.get("project_id") != project_id
        ):
            raise ValueError(f"素材转录记录归属已被篡改: {material_id}")
        duration_ms = material.get("duration_ms")
        spans = _trusted_transcript_spans(record, duration_ms, material_id)
        spans = _apply_transcript_corrections(project_id, material_id, spans)
        sentences.extend(build_speech_sentences(material_id, spans))
    if not sentences:
        raise ValueError("当前项目没有可靠的逐句转录，无法创建逻辑口播剪辑")
    passages = build_speech_passages(sentences, max_passage_duration_ms)
    return project, materials_dir, material_by_id, sentences, passages


def _build_logical_plan(
    passages: list[SpeechPassage],
    requirement: str,
    target_duration_ms: int,
    require_model: bool | None,
    *,
    project_id: str,
    previous_passage_ids: list[str] | None = None,
    variation_index: int = 0,
) -> tuple[LogicalEditPlan, str, str | None, dict]:
    """按模型策略生成逻辑叙事计划，并在允许时提供确定性降级。

    参数:
        passages: 已完成完整句保护的候选段落。
        requirement: 用户自然语言需求。
        target_duration_ms: 目标成片时长，单位毫秒。
        require_model: 是否强制使用AI；为空时读取桌面环境策略。
        project_id: 用于脱敏调用审计的项目ID。
        previous_passage_ids: 上一版方案已选择的可信候选ID。
        variation_index: 从零开始的方案序号。

    返回:
        叙事计划、规划方式、可选降级原因和脱敏模型调用审计。

    异常:
        ValueError: AI被强制要求但未配置或调用失败时抛出。
    """
    ai_required = (
        require_model
        if require_model is not None
        else os.environ.get("VIDEO_AGENT_REQUIRE_AI_NARRATIVE") == "1"
    )
    try:
        gateway, model_denial = _create_model_gateway()
    except Exception as error:
        gateway, model_denial = (
            None,
            f"{type(error).__name__}: {_safe_error_message(error)}",
        )
    if gateway is not None:
        started = monotonic()
        try:
            plan = _model_logical_plan(
                passages,
                requirement.strip(),
                target_duration_ms,
                gateway,
                previous_passage_ids,
                variation_index,
            )
            planning_method = "model_narrative"
            fallback_reason = None
            model_call = _record_model_call(
                "narrative_plan",
                "succeeded",
                started,
                project_id=project_id,
                candidate_count=len(passages),
            )
        except Exception as error:
            model_call = _record_model_call(
                "narrative_plan",
                "failed",
                started,
                project_id=project_id,
                error=error,
                candidate_count=len(passages),
            )
            if ai_required:
                raise ValueError(
                    f"AI叙事规划失败，已禁止规则降级: {_safe_error_message(error)}"
                ) from error
            plan = build_deterministic_narrative_plan(
                passages,
                requirement.strip(),
                target_duration_ms,
                previous_passage_ids,
            )
            planning_method = "deterministic_fallback"
            fallback_reason = f"{type(error).__name__}: {_safe_error_message(error)}"
    else:
        model_call = _record_model_call(
            "narrative_plan",
            "unavailable",
            monotonic(),
            project_id=project_id,
            detail=model_denial or "模型网关未配置",
            candidate_count=len(passages),
        )
        if ai_required:
            raise ValueError(f"AI叙事规划不可用: {model_denial or '模型网关未配置'}")
        plan = build_deterministic_narrative_plan(
            passages,
            requirement.strip(),
            target_duration_ms,
            previous_passage_ids,
        )
        planning_method = "deterministic_fallback"
        fallback_reason = model_denial or "模型网关未配置"
    return plan, planning_method, fallback_reason, model_call


def _record_model_call(
    operation: str,
    status: str,
    started: float,
    *,
    project_id: str | None = None,
    error: Exception | None = None,
    detail: str | None = None,
    candidate_count: int | None = None,
) -> dict:
    """持久化不包含提示词、字幕和凭据的模型调用审计。

    参数:
        operation: 模型调用业务类型。
        status: succeeded、failed或unavailable。
        started: 使用单调时钟记录的调用开始时间。
        project_id: 可选的关联项目ID。
        error: 可选的模型调用异常。
        detail: 可选的不可用原因。
        candidate_count: 可选的可信候选数量。

    返回:
        已持久化的脱敏审计记录。
    """
    record = {
        "id": f"model_call_{uuid4().hex}",
        "operation": operation,
        "status": status,
        "project_id": project_id,
        "model": os.environ.get("VIDEO_AGENT_MODEL", "") or None,
        "elapsed_ms": max(0, round((monotonic() - started) * 1000)),
        "candidate_count": candidate_count,
        "detail": (
            f"{type(error).__name__}: {_safe_error_message(error)}"
            if error is not None
            else detail
        ),
        "created_at": _now(),
    }
    return _write("model_calls", record)


def _logical_candidate_fingerprint(passages: list[SpeechPassage]) -> str:
    """计算候选段落内容与边界指纹，防止确认时使用变化后的转录。

    参数:
        passages: 待绑定的完整句候选段落。

    返回:
        覆盖候选ID、原文和时间边界的SHA-256十六进制摘要。
    """
    payload = "\n".join(
        f"{item.id}|{item.material_id}|{item.start_ms}|{item.end_ms}|{item.text}"
        for item in passages
    )
    return sha256(payload.encode("utf-8")).hexdigest()


def _create_logical_edit_record(
    project: dict,
    materials_dir: Path,
    material_by_id: dict[str, dict],
    sentences: list,
    passages: list[SpeechPassage],
    plan: LogicalEditPlan,
    planning_method: str,
    fallback_reason: str | None,
    narrative_plan_id: str | None = None,
) -> dict:
    """把已校验叙事计划转换为同步视频、原声和字幕时间线。

    参数:
        project: 已授权项目记录。
        materials_dir: 已授权素材根目录。
        material_by_id: 可信视频素材索引。
        sentences: 可信完整句列表。
        passages: 可信候选段落列表。
        plan: 已通过模型协议或确定性规则校验的叙事计划。
        planning_method: 本次使用的规划方式。
        fallback_reason: 可选的模型降级原因。
        narrative_plan_id: 可选的用户确认叙事方案ID。

    返回:
        已持久化的逻辑剪辑记录。

    异常:
        ValueError: 计划没有选择候选或素材视频流缺失时抛出。
    """
    passage_by_id = {item.id: item for item in passages}
    sentence_by_id = {item.id: item for item in sentences}
    video_clips, subtitle_clips, evidence = [], [], []
    timeline_start_ms = 0
    for index, slot in enumerate(plan.slots, start=1):
        passage = passage_by_id[slot.passage_id]
        material = material_by_id[passage.material_id]
        source = _require_within(Path(material["path"]), materials_dir, must_exist=True)
        video_clips.append(
            Clip(
                id=f"clip-{index}",
                source=source,
                source_start_ms=passage.start_ms,
                source_duration_ms=passage.duration_ms,
                timeline_start_ms=timeline_start_ms,
                duration_ms=passage.duration_ms,
                include_source_audio=any(
                    stream["type"] == "audio" for stream in material["streams"]
                ),
            )
        )
        for sentence_index, sentence_id in enumerate(passage.sentence_ids, start=1):
            sentence = sentence_by_id[sentence_id]
            subtitle_clips.append(
                Clip(
                    id=f"subtitle-{index}-{sentence_index}",
                    text=sentence.text,
                    timeline_start_ms=(
                        timeline_start_ms + sentence.start_ms - passage.start_ms
                    ),
                    duration_ms=sentence.duration_ms,
                )
            )
        evidence.append(
            {
                "passage_id": passage.id,
                "material_id": passage.material_id,
                "start_ms": passage.start_ms,
                "end_ms": passage.end_ms,
                "sentence_ids": list(passage.sentence_ids),
                "role": slot.role.value,
                "reason": slot.reason,
            }
        )
        timeline_start_ms += passage.duration_ms
    if not video_clips:
        raise ValueError("逻辑规划没有选出可用的完整句候选")
    first_material = material_by_id[passage_by_id[plan.slots[0].passage_id].material_id]
    first_stream = next(
        item for item in first_material["streams"] if item["type"] == "video"
    )
    timeline = Timeline(
        id=f"timeline_{uuid4().hex}",
        canvas=Canvas(
            width=first_stream.get("width") or 1920,
            height=first_stream.get("height") or 1080,
            fps=30,
        ),
        tracks=[
            Track(id="video-main", type=TrackType.VIDEO, clips=video_clips),
            Track(id="subtitle-main", type=TrackType.SUBTITLE, clips=subtitle_clips),
        ],
    )
    edit = {
        "id": f"edit_{uuid4().hex}",
        "project_id": project["id"],
        "requirement": plan.requirement,
        "narrative_plan_id": narrative_plan_id,
        "planning_method": planning_method,
        "fallback_reason": fallback_reason,
        "logical_plan": plan.model_dump(mode="json"),
        "selection_evidence": evidence,
        "timeline": timeline.model_dump(mode="json"),
        "created_at": _now(),
        "updated_at": _now(),
    }
    _write("edit_authorizations", {"id": edit["id"], "project_id": project["id"]})
    return _write("edits", edit)


@mcp.tool()
def edit_revise(edit_id: str, reason: str, operations: list[dict]) -> dict:
    """使用受控结构化操作创建新的剪辑修订版本。

    参数:
        edit_id: 待修订的原剪辑 ID。
        reason: 用户提出本次修改的自然语言原因。
        operations: 删除、调序、裁剪或可信片段替换操作列表。

    返回:
        保留原剪辑并新建的修订剪辑记录。

    异常:
        ValueError: 原剪辑、素材索引、修订操作、裁剪范围或替换片段不可信时抛出。
        OSError: 项目、素材、片段或剪辑记录无法读写时抛出。
    """
    original, project = _authorized_edit(edit_id)
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise ValueError("剪辑修订原因不能为空")
    parsed = parse_revision_operations(operations)
    material_index = _read("materials", project["id"])
    if material_index.get("id") != project["id"]:
        raise ValueError(f"素材索引项目归属已被篡改: {project['id']}")
    materials_dir = Path(project["materials_dir"])
    materials_by_id: dict[str, dict] = {}
    materials_by_path: dict[Path, dict] = {}
    for material in material_index.get("materials", []):
        source = _require_within(Path(material["path"]), materials_dir, must_exist=True)
        relative_path = source.relative_to(materials_dir.resolve()).as_posix()
        material_id = material.get("id")
        duration_ms = material.get("duration_ms")
        if (
            not isinstance(material_id, str)
            or not isinstance(duration_ms, int)
            or duration_ms <= 0
            or material.get("relative_path") != relative_path
            or material_id != _material_id(project["id"], relative_path)
            or material_id in materials_by_id
        ):
            raise ValueError(f"素材索引记录已被篡改: {material_id}")
        materials_by_id[material_id] = material
        materials_by_path[source] = material

    timeline = Timeline.model_validate(original["timeline"])
    for operation in parsed:
        if operation.operation != "trim":
            continue
        clip = next(
            (
                item
                for track in timeline.tracks
                for item in track.clips
                if item.id == operation.clip_id
            ),
            None,
        )
        if clip is None or clip.source is None:
            continue
        material = materials_by_path.get(Path(clip.source).resolve())
        source_start_ms = (
            operation.source_start_ms
            if operation.source_start_ms is not None
            else clip.source_start_ms
        )
        if (
            material is None
            or source_start_ms + operation.duration_ms > material["duration_ms"]
        ):
            raise ValueError(f"修订裁剪范围越过可信素材时长: {operation.clip_id}")

    replacement_clips = {}
    for segment in _trusted_project_segments(
        project["id"], list(materials_by_id.values())
    ):
        material = materials_by_id[segment["material_id"]]
        duration_ms = segment["end_ms"] - segment["start_ms"]
        replacement_clips[segment["id"]] = Clip(
            id=f"replacement-{segment['id']}",
            source=Path(material["path"]),
            source_start_ms=segment["start_ms"],
            source_duration_ms=duration_ms,
            timeline_start_ms=0,
            duration_ms=duration_ms,
            include_source_audio=any(
                stream["type"] == "audio" for stream in material["streams"]
            ),
        )

    revised_timeline = revise_video_timeline(
        timeline,
        parsed,
        replacement_clips,
        f"timeline_{uuid4().hex}",
    )
    revised_id = f"edit_{uuid4().hex}"
    revised = {
        **original,
        "id": revised_id,
        "parent_edit_id": edit_id,
        "revision_reason": normalized_reason,
        "revision_operations": [item.model_dump(mode="json") for item in parsed],
        "timeline": revised_timeline.model_dump(mode="json"),
        "created_at": _now(),
        "updated_at": _now(),
    }
    _write(
        "edit_authorizations",
        {"id": revised_id, "project_id": original["project_id"]},
    )
    return _write("edits", revised)


@mcp.tool()
def edit_render_preview(edit_id: str) -> dict:
    """提交渲染指定剪辑 FFmpeg 预览的后台任务。

    参数:
        edit_id: 待渲染剪辑 ID。

    返回:
        已排队的预览渲染任务记录。

    异常:
        ValueError: 剪辑归属、素材引用或项目目录授权被篡改时抛出。
        OSError: 项目、剪辑或任务记录无法读写时抛出。
    """
    edit, _ = _authorized_edit(edit_id)
    task = _new_task("render_preview", edit["project_id"], edit_id)

    def operation() -> tuple[str, dict]:
        """渲染预览并校验产物仍位于授权输出目录。

        返回:
            完成消息和预览输出摘要。
        """
        current_edit, project = _authorized_edit(edit_id)
        output_dir = Path(project["output_dir"])
        output = _require_within(output_dir / f"{edit_id}-preview.mp4", output_dir)
        rendered = render_preview(
            Timeline.model_validate(current_edit["timeline"]), output
        )
        rendered = _require_within(Path(rendered), output_dir)
        return "预览渲染完成", {"output": str(rendered)}

    return _submit_task(task, operation)


@mcp.tool()
def task_get_status(task_id: str) -> dict:
    """查询本地任务状态。

    参数:
        task_id: 待查询任务 ID。

    返回:
        持久化的任务记录。

    异常:
        ValueError: 任务不存在时抛出。
    """
    return _read("tasks", task_id)


mcp.tool()(edit_export_jianying)


@mcp.tool()
def task_cancel(task_id: str) -> dict:
    """请求取消本地异步任务。

    参数:
        task_id: 待取消任务 ID。

    返回:
        已持久化取消请求的任务记录；最终状态任务保持不变。

    异常:
        ValueError: 任务不存在时抛出。
        OSError: 任务记录无法读写时抛出。
    """
    with _STATE_LOCK:
        task = _read("tasks", task_id)
        if task["status"] in {"completed", "failed", "cancelled", "interrupted"}:
            return task
        task.update(
            status="cancel_requested",
            cancel_requested=True,
            message="已请求取消，等待当前操作结束",
            updated_at=_now(),
        )
        return _write("tasks", task)


def main() -> None:
    """通过标准输入输出启动 Video Agent MCP Server。"""
    apply_desktop_environment()
    mcp.run(transport="stdio")
