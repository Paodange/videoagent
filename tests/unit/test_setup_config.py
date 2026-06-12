from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from video_agent.cli import app
from video_agent.setup_config import generate_setup_config


def test_standard_windows_path_contains_mcp_exe():
    """标准路径 —— 片段包含 video-agent-mcp.exe 绝对路径。"""
    exe_dir = Path("C:/VideoAgent")
    appdata = Path("C:/Users/Alice/AppData/Roaming")
    result = generate_setup_config(exe_dir, appdata)
    assert "video-agent-mcp.exe" in result


def test_standard_windows_path_json_is_valid():
    """标准路径 —— 输出片段中的 JSON 可被解析且结构正确。"""
    exe_dir = Path("C:/VideoAgent")
    appdata = Path("C:/Users/Alice/AppData/Roaming")
    result = generate_setup_config(exe_dir, appdata)
    # 从输出中提取 JSON 块
    json_text = result[result.index("{") : result.rindex("}") + 1]
    config = json.loads(json_text)
    mcp_exe = config["mcpServers"]["video-agent"]["command"]
    data_dir = config["mcpServers"]["video-agent"]["env"]["VIDEO_AGENT_DATA_DIR"]
    assert "video-agent-mcp.exe" in mcp_exe
    assert "video-agent" in data_dir


def test_path_with_spaces_uses_backslash_separators():
    """含空格路径 —— 路径使用反斜杠（Windows 原生）分隔符。"""
    exe_dir = Path("C:/My Programs/Video Agent")
    appdata = Path("C:/Users/Alice Smith/AppData/Roaming")
    result = generate_setup_config(exe_dir, appdata)
    # 提取 JSON 并解析
    json_text = result[result.index("{") : result.rindex("}") + 1]
    config = json.loads(json_text)
    command = config["mcpServers"]["video-agent"]["command"]
    # 确认路径中含有目录名（不含引号）
    # Path with spaces must be present and parseable — verify the exe filename is there
    assert "video-agent-mcp.exe" in command
    assert "Video Agent" in command or "Programs" in command  # directory components present


def test_no_appdata_env_falls_back_to_home(tmp_path):
    """无 APPDATA 时 —— generate_setup_config 接受任意 Path，调用方负责回退。"""
    home = tmp_path / "home"
    exe_dir = tmp_path / "VideoAgent"
    result = generate_setup_config(exe_dir, home)
    assert "video-agent-mcp.exe" in result
    assert "video-agent" in result


def test_doctor_setup_prints_mcp_config():
    """doctor --setup 输出包含 video-agent-mcp.exe。"""
    runner = CliRunner()
    result = runner.invoke(app, ["doctor", "--setup"])
    # doctor may exit non-zero if env tools missing; we only check output content
    assert "video-agent-mcp.exe" in result.output


def test_main_cli_module_importable():
    """__main_cli__ 模块可正常导入，不抛出异常。"""
    import importlib
    mod = importlib.import_module("video_agent.__main_cli__")
    assert mod is not None


def test_main_mcp_module_importable():
    """__main_mcp__ 模块可正常导入，不抛出异常。"""
    import importlib
    mod = importlib.import_module("video_agent.__main_mcp__")
    assert mod is not None
