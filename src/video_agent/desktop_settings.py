from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from datetime import UTC, datetime
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from video_agent.models.gateway import ModelGatewayConfig, OpenAICompatibleModelGateway
from video_agent.runtime import (
    DesktopConfig,
    app_data_dir,
    apply_desktop_environment,
    executable_dir,
    load_desktop_config,
    save_desktop_config,
)
from video_agent.security import redact
from video_agent.storage import SQLiteRecordStore


_MODES = {"offline", "local_model", "cloud_model"}
_PROVIDERS = {"none", "bailian", "mimo", "custom"}


def authorize_desktop_workspace(materials_dir: str, output_dir: str) -> dict[str, str]:
    """把用户刚选择的素材目录和桌面输出目录写入安全授权配置。

    参数:
        materials_dir: 用户通过原生文件夹选择器授权的素材根目录。
        output_dir: 桌面应用用于预览和导入包的输出根目录。

    返回:
        规范化后的素材与输出授权根目录。

    异常:
        ValueError: 路径为空或素材目录不存在时抛出。
        OSError: 配置或授权文件无法保存时抛出。
    """
    if not materials_dir.strip() or not output_dir.strip():
        raise ValueError("素材目录和输出目录不能为空")
    materials = Path(materials_dir).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    if not materials.is_dir():
        raise ValueError(f"素材目录不存在或无法访问: {materials}")
    current = load_desktop_config() or _default_config()
    updated = current.model_copy(
        update={"materials_dir": materials, "output_dir": output}
    )
    save_desktop_config(updated)
    apply_desktop_environment(updated)
    return {"materials_dir": str(materials), "output_dir": str(output)}


def get_desktop_model_settings() -> dict[str, Any]:
    """读取可展示的桌面模型设置，并始终隐藏API Key原文。

    返回:
        包含模型、语音识别、AI强制策略和脱敏凭据状态的设置。
    """
    config = load_desktop_config() or _default_config()
    return _public_settings(config)


def update_desktop_model_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """校验并保存桌面模型设置，同时刷新当前桥接进程环境。

    参数:
        settings: 前端提交的模式、供应商、模型连接和AI策略字段。

    返回:
        保存后的脱敏桌面模型设置。

    异常:
        ValueError: 设置字段、模式、URL或必填模型参数不合法时抛出。
        OSError: 配置文件无法保存时抛出。
    """
    allowed = {
        "mode",
        "provider",
        "base_url",
        "model",
        "api_key",
        "clear_api_key",
        "whisper_model",
        "require_ai_narrative",
    }
    unknown = set(settings) - allowed
    if unknown:
        raise ValueError(f"包含未知模型设置字段: {', '.join(sorted(unknown))}")
    current = load_desktop_config() or _default_config()
    mode = _required_choice(settings, "mode", _MODES)
    provider = _required_choice(settings, "provider", _PROVIDERS)
    base_url = _optional_text(settings.get("base_url"))
    model = _optional_text(settings.get("model"))
    if mode != "offline":
        _validate_connection_fields(base_url, model)
    api_key = current.model_api_key
    if settings.get("clear_api_key") is True:
        api_key = None
    elif _optional_text(settings.get("api_key")):
        api_key = _optional_text(settings.get("api_key"))
    if mode == "cloud_model" and not api_key:
        raise ValueError("云模型模式必须配置API Key")
    whisper_model = _optional_text(settings.get("whisper_model"))
    require_ai = settings.get("require_ai_narrative", False)
    if not isinstance(require_ai, bool):
        raise ValueError("require_ai_narrative 必须是布尔值")
    updated = current.model_copy(
        update={
            "mode": mode,
            "provider": provider,
            "model_base_url": base_url,
            "model_api_key": api_key,
            "model": model,
            "whisper_model": whisper_model,
            "require_ai_narrative": require_ai,
        }
    )
    save_desktop_config(updated)
    apply_desktop_environment(updated)
    return _public_settings(updated)


def test_desktop_model_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """使用尚未保存的界面输入测试OpenAI-compatible文本模型连接。

    参数:
        settings: 包含模型地址、名称和可选API Key的设置草稿。

    返回:
        模型连接成功状态、模型名称和用户可读说明。

    异常:
        ValueError: 模式、地址、模型名或凭据不完整时抛出。
        ModelGatewayError: 模型HTTP调用或结构化响应校验失败时抛出。
    """
    current = load_desktop_config() or _default_config()
    mode = settings.get("mode")
    if mode not in {"local_model", "cloud_model"}:
        raise ValueError("请先选择本地模型或云模型模式")
    base_url = _optional_text(settings.get("base_url")) or current.model_base_url
    model = _optional_text(settings.get("model")) or current.model
    _validate_connection_fields(base_url, model)
    api_key = _optional_text(settings.get("api_key")) or current.model_api_key
    if mode == "cloud_model" and not api_key:
        raise ValueError("云模型连接测试需要API Key")
    gateway = OpenAICompatibleModelGateway(
        ModelGatewayConfig(base_url=base_url, model=model, api_key=api_key)
    )
    return {
        "connected": True,
        "model": model,
        "message": gateway.test_connection(),
    }


def complete_desktop_requirements(
    requirement: str,
    theme: str,
    target_duration_ms: int,
    narrative: str,
) -> dict[str, Any]:
    """使用当前已保存模型补全桌面端创作需求。

    参数:
        requirement: 用户当前输入的自然语言需求。
        theme: 当前主题。
        target_duration_ms: 当前目标时长，单位毫秒。
        narrative: 当前叙事方式。

    返回:
        模型生成并通过严格校验的结构化创作需求。

    异常:
        ValueError: 输入为空、时长非法或文本模型尚未配置时抛出。
        ModelGatewayError: 模型调用或结构化响应校验失败时抛出。
    """
    values = [requirement.strip(), theme.strip(), narrative.strip()]
    if not all(values):
        raise ValueError("需求、主题和叙事方式不能为空")
    if target_duration_ms <= 0:
        raise ValueError("目标时长必须大于零")
    config = load_desktop_config() or _default_config()
    if config.mode == "offline" or not config.model_base_url or not config.model:
        raise ValueError("请先配置并保存可用的文本模型")
    gateway = OpenAICompatibleModelGateway(
        ModelGatewayConfig(
            base_url=config.model_base_url,
            model=config.model,
            api_key=config.model_api_key,
        )
    )
    started = monotonic()
    try:
        proposal = gateway.complete_requirements(
            values[0], values[1], target_duration_ms, values[2]
        )
    except Exception as error:
        _record_desktop_model_call(
            "requirement_completion", "failed", config.model, started, error
        )
        raise
    return {
        **proposal,
        "model_call": _record_desktop_model_call(
            "requirement_completion", "succeeded", config.model, started
        ),
    }


def parse_desktop_generation_requirement(
    requirement: str,
    theme: str,
    target_duration_ms: int,
    narrative: str,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """使用当前文本模型解析用户的视频生成需求。

    参数:
        requirement: 用户输入的自然语言生成需求。
        theme: 创作设置提供的默认主题。
        target_duration_ms: 创作设置提供的默认目标时长，单位毫秒。
        narrative: 创作设置提供的默认叙事方式。
        progress_callback: 可选的安全模型流式回复接收函数。

    返回:
        模型解析并通过严格校验的结构化需求及脱敏调用记录。

    异常:
        ValueError: 输入、时长或桌面模型配置不合法时抛出。
        ModelGatewayError: 模型调用或结构化响应校验失败时抛出。
    """
    normalized = requirement.strip()
    if not normalized:
        raise ValueError("视频生成需求不能为空")
    defaults = {
        "theme": theme.strip() or "未指定",
        "target_duration_ms": target_duration_ms,
        "narrative": narrative.strip() or "故事叙述",
    }
    if target_duration_ms <= 0:
        raise ValueError("目标时长必须大于零")
    config = load_desktop_config() or _default_config()
    if config.mode == "offline" or not config.model_base_url or not config.model:
        raise ValueError("请先配置并保存可用的文本模型")
    gateway = OpenAICompatibleModelGateway(
        ModelGatewayConfig(
            base_url=config.model_base_url,
            model=config.model,
            api_key=config.model_api_key,
        )
    )
    started = monotonic()
    try:
        parsed = (
            gateway.parse_generation_requirement(
                normalized, defaults, progress_callback=progress_callback
            )
            if progress_callback is not None
            else gateway.parse_generation_requirement(normalized, defaults)
        )
    except Exception as error:
        _record_desktop_model_call(
            "generation_requirement_parsing", "failed", config.model, started, error
        )
        raise
    return {
        **parsed,
        "model_call": _record_desktop_model_call(
            "generation_requirement_parsing", "succeeded", config.model, started
        ),
    }


def parse_desktop_edit_revision(
    instruction: str,
    clips: list[dict[str, Any]],
    current: dict[str, Any],
) -> dict[str, Any]:
    """使用当前文本模型解析生成后的自然语言剪辑修改。

    参数:
        instruction: 用户针对当前成片提出的自然语言修改。
        clips: 前端提供的可信片段ID、序号、时长、来源名和字幕摘要。
        current: 当前成片需求、目标时长和叙事方式。

    返回:
        通过严格校验的局部修订或整体重规划意图及脱敏调用记录。

    异常:
        ValueError: 指令、片段上下文或模型配置不合法时抛出。
        ModelGatewayError: 模型调用或结构化响应校验失败时抛出。
    """
    normalized = instruction.strip()
    if not normalized:
        raise ValueError("视频修改指令不能为空")
    if not clips or any(not isinstance(item, dict) for item in clips):
        raise ValueError("当前成片必须包含可修改的视频片段")
    if not isinstance(current, dict):
        raise ValueError("当前成片上下文必须是JSON对象")
    config = load_desktop_config() or _default_config()
    if config.mode == "offline" or not config.model_base_url or not config.model:
        raise ValueError("请先配置并保存可用的文本模型")
    gateway = OpenAICompatibleModelGateway(
        ModelGatewayConfig(
            base_url=config.model_base_url,
            model=config.model,
            api_key=config.model_api_key,
        )
    )
    started = monotonic()
    try:
        parsed = gateway.parse_edit_revision(normalized, clips, current)
    except Exception as error:
        _record_desktop_model_call(
            "edit_revision_parsing", "failed", config.model, started, error
        )
        raise
    return {
        **parsed,
        "model_call": _record_desktop_model_call(
            "edit_revision_parsing", "succeeded", config.model, started
        ),
    }


def _record_desktop_model_call(
    operation: str,
    status: str,
    model: str | None,
    started: float,
    error: Exception | None = None,
) -> dict[str, Any]:
    """持久化桌面模型调用的脱敏审计记录。

    参数:
        operation: 模型调用业务类型。
        status: succeeded或failed。
        model: 已配置的模型名称。
        started: 使用单调时钟记录的调用开始时间。
        error: 可选的模型调用异常。

    返回:
        不包含提示词、素材文本和凭据的审计记录。
    """
    record = {
        "id": f"model_call_{uuid4().hex}",
        "operation": operation,
        "status": status,
        "project_id": None,
        "model": model,
        "elapsed_ms": max(0, round((monotonic() - started) * 1000)),
        "candidate_count": None,
        "detail": (
            str(redact(f"{type(error).__name__}: {error}")) if error else None
        ),
        "created_at": datetime.now(UTC).isoformat(),
    }
    return SQLiteRecordStore(app_data_dir() / "data").write("model_calls", record)


def _default_config() -> DesktopConfig:
    """创建尚未完成首次设置时可编辑的安全默认桌面配置。

    返回:
        使用用户应用数据目录作为素材与输出根目录的离线配置。
    """
    root = app_data_dir()
    bundled_small = executable_dir() / "models" / "whisper" / "small" / "model.bin"
    return DesktopConfig(
        materials_dir=root / "materials",
        output_dir=root / "output",
        whisper_model="small" if bundled_small.is_file() else None,
    )


def _public_settings(config: DesktopConfig) -> dict[str, Any]:
    """把桌面配置转换为不会泄露API Key的前端设置。

    参数:
        config: 已校验的桌面配置。

    返回:
        可安全发送到WebView2的设置字典。
    """
    configured = bool(config.model_base_url and config.model)
    return {
        "mode": config.mode,
        "provider": config.provider,
        "base_url": config.model_base_url or "",
        "model": config.model or "",
        "api_key_configured": bool(config.model_api_key),
        "whisper_model": config.whisper_model or "",
        "require_ai_narrative": config.require_ai_narrative,
        "model_ready": config.mode != "offline" and configured,
    }


def _required_choice(settings: dict[str, Any], name: str, choices: set[str]) -> str:
    """读取并校验枚举型设置字段。

    参数:
        settings: 前端设置字典。
        name: 待读取的字段名。
        choices: 允许的字段值集合。

    返回:
        通过校验的字符串值。

    异常:
        ValueError: 字段不在允许集合内时抛出。
    """
    value = settings.get(name)
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{name} 必须是: {', '.join(sorted(choices))}")
    return value


def _optional_text(value: Any) -> str | None:
    """规范化可选文本设置。

    参数:
        value: 任意前端字段值。

    返回:
        去除首尾空白的非空字符串；空值返回None。

    异常:
        ValueError: 字段不是字符串或空值时抛出。
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("模型设置文本字段必须是字符串")
    return value.strip() or None


def _validate_connection_fields(base_url: str | None, model: str | None) -> None:
    """校验模型地址和模型名称满足OpenAI-compatible连接要求。

    参数:
        base_url: 模型服务基础URL。
        model: 模型名称。

    异常:
        ValueError: 地址、模型名为空或URL包含凭据时抛出。
    """
    if not base_url or not model:
        raise ValueError("模型地址和模型名称不能为空")
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("模型地址必须是有效的HTTP或HTTPS URL")
    if parsed.username or parsed.password:
        raise ValueError("模型地址不能内嵌用户名或密码")
