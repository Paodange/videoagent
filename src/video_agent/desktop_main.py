from __future__ import annotations

import sys
from pathlib import Path


def main() -> None:
    """根据安装版可执行文件名称启动设置、MCP 服务或 CLI。"""
    executable = Path(sys.executable).stem.lower()
    if executable == "superagent-mcp":
        from video_agent.mcp.server import main as mcp_main

        mcp_main()
        return
    if executable == "superagent-cli":
        from video_agent.cli import main as cli_main

        cli_main()
        return
    if executable == "superagent-bridge":
        from video_agent.desktop_bridge import main as bridge_main

        bridge_main()
        return
    from video_agent.setup_wizard import main as setup_main

    setup_main()


if __name__ == "__main__":
    main()
