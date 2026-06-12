"""提供与具体模型供应商解耦的模型访问能力。"""

from video_agent.models.gateway import (
    ModelGatewayConfig,
    ModelGatewayError,
    OpenAICompatibleModelGateway,
)

__all__ = ["ModelGatewayConfig", "ModelGatewayError", "OpenAICompatibleModelGateway"]
