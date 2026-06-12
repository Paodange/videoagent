from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TrialMode(StrEnum):
    """定义个人试用版可选择的模型运行模式。"""

    OFFLINE = "offline"
    LOCAL_MODEL = "local_model"
    CLOUD_MODEL = "cloud_model"


class TrialConfig(BaseModel):
    """定义默认本地优先、显式授权外部能力的试用配置。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: TrialMode = TrialMode.OFFLINE
    allowed_material_roots: tuple[Path, ...] = ()
    allowed_output_roots: tuple[Path, ...] = ()
    allow_cloud_model: bool = False
    allow_remote_visual_analysis: bool = False
    diagnostics_screenshots: bool = False
    telemetry: bool = False
    log_retention_days: int = Field(default=14, ge=1, le=365)
    log_max_size_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=1024 * 1024 * 1024
    )

    @field_validator("allowed_material_roots", "allowed_output_roots")
    @classmethod
    def validate_roots(cls, roots: tuple[Path, ...]) -> tuple[Path, ...]:
        """校验并规范化预批准根目录。

        参数:
            roots: 待校验的预批准根目录。

        返回:
            解析符号链接并去重后的绝对目录。

        异常:
            ValueError: 根目录不是已存在的绝对目录时抛出。
        """
        resolved: list[Path] = []
        for root in roots:
            if not root.is_absolute():
                raise ValueError("预批准根目录必须是绝对路径")
            try:
                normalized = root.resolve(strict=True)
            except OSError as exc:
                raise ValueError(f"预批准根目录不存在或无法访问: {root}") from exc
            if not normalized.is_dir():
                raise ValueError(f"预批准根目录不是目录: {root}")
            if normalized not in resolved:
                resolved.append(normalized)
        return tuple(resolved)

    @model_validator(mode="after")
    def validate_remote_permissions(self) -> TrialConfig:
        """校验云模型相关能力均经过显式授权。

        返回:
            权限组合有效的当前配置。

        异常:
            ValueError: 云模型模式或远程视觉分析未被显式授权时抛出。
        """
        if self.mode == TrialMode.CLOUD_MODEL and not self.allow_cloud_model:
            raise ValueError("cloud_model 模式必须显式启用 allow_cloud_model")
        if self.allow_remote_visual_analysis and not self.allow_cloud_model:
            raise ValueError("远程视觉分析必须先显式启用云模型")
        return self


def load_trial_config(path: Path) -> TrialConfig:
    """从明确指定的 JSON 文件加载试用配置，文件缺失时返回安全默认值。

    参数:
        path: 明确指定的试用配置 JSON 文件路径。

    返回:
        经严格校验的试用配置。

    异常:
        OSError: 配置文件存在但无法读取时抛出。
        json.JSONDecodeError: 配置文件不是合法 JSON 时抛出。
        pydantic.ValidationError: 配置内容不符合严格 Schema 时抛出。
    """
    if not path.exists():
        return TrialConfig()
    data = json.loads(path.read_text(encoding="utf-8"))
    return TrialConfig.model_validate(data)
