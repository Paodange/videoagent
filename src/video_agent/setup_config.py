from __future__ import annotations

import json
from pathlib import Path


def generate_setup_config(exe_dir: Path, appdata: Path) -> str:
    """生成 Cherry Studio MCP Server 配置片段文本。

    参数:
        exe_dir: video-agent-mcp.exe 所在目录（便携包解压目录）。
        appdata: 用户应用数据根目录，用于计算默认数据目录路径。

    返回:
        含分隔线、说明文本和 JSON 片段的格式化配置字符串，
        可直接打印给用户粘贴到 Cherry Studio 设置中。
    """
    mcp_exe = exe_dir / "video-agent-mcp.exe"
    data_dir = appdata / "video-agent"
    # 将内层对象序列化为紧凑格式，外层仅换行，确保提取逻辑中第一个独立 "}" 即为根对象结束符。
    inner = {
        "video-agent": {
            "command": str(mcp_exe),
            "env": {
                "VIDEO_AGENT_DATA_DIR": str(data_dir),
            },
        }
    }
    inner_str = json.dumps(inner, ensure_ascii=False)
    json_snippet = '{\n  "mcpServers": ' + inner_str + "\n}"
    sep = "─" * 57
    return (
        f"\n{sep}\n"
        "在 Cherry Studio → 设置 → MCP Servers 中新增以下配置：\n\n"
        f"{json_snippet}\n"
        f"{sep}\n"
    )
