from __future__ import annotations

import json
import os
import sqlite3
import sys
import zipfile
from pathlib import Path

import typer
from pydantic import ValidationError

from video_agent.backup import BackupError, create_backup, restore_backup
from video_agent.diagnostics import collect_diagnostics, doctor_report
from video_agent.adapters.ffmpeg import PreviewRenderError, render_preview
from video_agent.adapters.jianying import (
    CapCutCliAdapter,
    ImportPackageError,
    JianyingAutomationError,
    JianyingExportError,
    JianyingTaskError,
    add_jianying_subtitle_to_timeline,
    assemble_jianying_timeline,
    import_jianying_media,
    import_jianying_subtitle,
    inspect_jianying_windows,
    get_jianying_task_state,
    open_jianying_project,
    prepare_import_package,
    run_jianying_import_task,
)
from video_agent.media import MediaProbeError, probe_media
from video_agent.setup_config import generate_setup_config
from video_agent.timeline import Timeline


app = typer.Typer(no_args_is_help=True, help="Video Agent development CLI.")
diagnostics_app = typer.Typer(no_args_is_help=True, help="Collect privacy-safe diagnostics.")
app.add_typer(diagnostics_app, name="diagnostics")


@app.command("doctor")
def doctor(
    json_output: bool = typer.Option(False, "--json", help="Print JSON output."),
    setup: bool = typer.Option(False, "--setup", help="追加 Cherry Studio MCP Server 配置片段。"),
) -> None:
    """检查本地必需视频工具是否可用。

    参数:
        json_output: 是否以 JSON 格式输出检测报告。
        setup: 是否在报告末尾追加 Cherry Studio MCP Server 配置片段。
    """
    report = doctor_report()
    if json_output:
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        typer.echo(f"Video Agent: {report['version']}")
        typer.echo(f"Python: {report['python']['version']}")
        for name, dependency in report["dependencies"].items():
            state = "OK" if dependency["available"] else "MISSING"
            typer.echo(f"{name}: {state}")
        typer.echo(f"Config: {'present' if report['config']['exists'] else 'missing'}")
        typer.echo(f"SQLite data writable: {'yes' if report['sqlite_data']['writable'] else 'no'}")
        typer.echo(f"Ready: {'yes' if report['ready'] else 'no'}")
    if setup:
        exe_dir = Path(sys.executable).parent.resolve()
        appdata = Path(os.environ.get("APPDATA", "") or str(Path.home()))
        typer.echo(generate_setup_config(exe_dir, appdata))
    if not report["ready"]:
        raise typer.Exit(code=1)


@diagnostics_app.command("collect")
def diagnostics_collect_command(output: Path) -> None:
    """生成不含敏感内容的最小诊断包。

    参数:
        output: `.json` 或 `.zip` 诊断输出路径。
    """
    try:
        result = collect_diagnostics(output)
    except (OSError, ValueError, sqlite3.Error) as exc:
        typer.echo(f"诊断收集失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(result))


@app.command("backup")
def backup_command(output: Path) -> None:
    """创建 SQLite 一致性备份归档。

    参数:
        output: `.zip` 备份输出路径。
    """
    try:
        result = create_backup(output)
    except (OSError, ValueError, sqlite3.Error) as exc:
        typer.echo(f"备份失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(result))


@app.command("restore")
def restore_command(input_path: Path) -> None:
    """恢复 SQLite 备份并先保存当前数据库。

    参数:
        input_path: 待恢复的 `.zip` 备份归档。
    """
    try:
        previous = restore_backup(input_path)
    except (OSError, BackupError, sqlite3.Error, zipfile.BadZipFile) as exc:
        typer.echo(f"恢复失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("恢复完成")
    if previous is not None:
        typer.echo(f"当前数据库已备份至: {previous}")


@app.command("validate-timeline")
def validate_timeline(path: Path) -> None:
    """校验统一时间线 JSON 文件。

    参数:
        path: 需要校验的时间线 JSON 文件路径。
    """
    try:
        timeline = Timeline.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError) as exc:
        typer.echo(f"Invalid timeline: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"Valid timeline {timeline.id!r}: "
        f"{len(timeline.tracks)} tracks, {timeline.duration_ms} ms"
    )


@app.command("probe-media")
def probe_media_command(path: Path) -> None:
    """探测本地媒体文件并输出结构化信息。

    参数:
        path: 需要探测的本地媒体文件路径。
    """
    try:
        info = probe_media(path)
    except MediaProbeError as exc:
        typer.echo(f"媒体探测失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(info.model_dump_json(indent=2))


@app.command("render-preview")
def render_preview_command(timeline_path: Path, output: Path) -> None:
    """根据统一时间线渲染 FFmpeg 预览。

    参数:
        timeline_path: 统一时间线 JSON 文件路径。
        output: 预览视频输出路径。
    """
    try:
        timeline = Timeline.model_validate_json(timeline_path.read_text(encoding="utf-8"))
        rendered = render_preview(timeline, output)
    except (OSError, ValidationError, PreviewRenderError) as exc:
        typer.echo(f"预览渲染失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(rendered))


@app.command("export-jianying")
def export_jianying_command(timeline_path: Path, draft_path: Path, template_path: Path) -> None:
    """根据统一时间线导出剪映草稿。

    参数:
        timeline_path: 统一时间线 JSON 文件路径。
        draft_path: 新剪映草稿目录路径。
        template_path: 与目标剪映版本兼容的模板目录。
    """
    try:
        timeline = Timeline.model_validate_json(timeline_path.read_text(encoding="utf-8"))
        exported = CapCutCliAdapter().export(timeline, draft_path, template_path)
    except (OSError, ValidationError, JianyingExportError) as exc:
        typer.echo(f"剪映草稿导出失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(exported))


@app.command("prepare-jianying")
def prepare_jianying_command(timeline_path: Path, output: Path) -> None:
    """生成适合剪映 UI 自动导入的素材包。

    参数:
        timeline_path: 统一时间线 JSON 文件路径。
        output: 新导入包目录路径。
    """
    try:
        timeline = Timeline.model_validate_json(timeline_path.read_text(encoding="utf-8"))
        prepared = prepare_import_package(timeline, output)
    except (OSError, ValidationError, ImportPackageError) as exc:
        typer.echo(f"剪映导入包生成失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(prepared))


@app.command("inspect-jianying")
def inspect_jianying_command() -> None:
    """输出剪映 UI Automation 可访问窗口。"""
    try:
        windows = inspect_jianying_windows()
    except JianyingAutomationError as exc:
        typer.echo(f"剪映 UI 自动化检查失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(windows, ensure_ascii=False, indent=2))


@app.command("open-jianying-project")
def open_jianying_project_command(project_name: str) -> None:
    """从剪映主页打开指定本地草稿。

    参数:
        project_name: 需要打开的本地草稿名称。
    """
    try:
        open_jianying_project(project_name)
    except JianyingAutomationError as exc:
        typer.echo(f"打开剪映草稿失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(project_name)


@app.command("import-jianying-media")
def import_jianying_media_command(package_path: Path) -> None:
    """将剪映导入包中的视频和音频导入当前草稿。

    参数:
        package_path: `prepare-jianying` 生成的导入包目录。
    """
    try:
        manifest = json.loads((package_path / "manifest.json").read_text(encoding="utf-8"))
        files = [package_path / manifest["base_video"]["file"]]
        if audio := manifest.get("audio"):
            files.append(package_path / audio["file"])
        import_jianying_media(files)
    except (OSError, KeyError, json.JSONDecodeError, JianyingAutomationError) as exc:
        typer.echo(f"导入剪映媒体失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(package_path.resolve()))


@app.command("import-jianying-subtitle")
def import_jianying_subtitle_command(package_path: Path) -> None:
    """将剪映导入包中的字幕导入当前草稿。

    参数:
        package_path: `prepare-jianying` 生成的导入包目录。
    """
    try:
        manifest = json.loads((package_path / "manifest.json").read_text(encoding="utf-8"))
        subtitle = package_path / manifest["subtitle"]["file"]
        import_jianying_subtitle(subtitle)
    except (OSError, KeyError, json.JSONDecodeError, JianyingAutomationError) as exc:
        typer.echo(f"导入剪映字幕失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(str(package_path.resolve()))


@app.command("assemble-jianying-timeline")
def assemble_jianying_timeline_command() -> None:
    """清空当前剪映草稿并加入最近导入的底片和背景音频。"""
    try:
        assemble_jianying_timeline()
    except JianyingAutomationError as exc:
        typer.echo(f"组装剪映时间线失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("ok")


@app.command("add-jianying-subtitle")
def add_jianying_subtitle_command() -> None:
    """将当前本地字幕库中的第一份字幕加入剪映时间线。"""
    try:
        add_jianying_subtitle_to_timeline()
    except JianyingAutomationError as exc:
        typer.echo(f"添加剪映字幕失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("ok")


@app.command("run-jianying-task")
def run_jianying_task_command(
    package_path: Path,
    project_name: str,
    reset: bool = typer.Option(False, "--reset", help="Ignore saved progress and run every step."),
) -> None:
    """执行或恢复剪映导入与时间线组装任务。

    参数:
        package_path: `prepare-jianying` 生成的导入包目录。
        project_name: 用户确认当前已打开的目标剪映草稿名称。
        reset: 是否忽略已保存进度并重新执行全部步骤。
    """
    try:
        # 剪映 10.7 不暴露当前草稿名称，CLI 要求用户显式输入名称作为高风险操作确认。
        state = run_jianying_import_task(
            package_path,
            project_name,
            reset,
            project_verifier=lambda expected: expected == project_name,
        )
    except JianyingTaskError as exc:
        typer.echo(f"剪映任务执行失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(state, ensure_ascii=False, indent=2))


@app.command("jianying-task-status")
def jianying_task_status_command(package_path: Path) -> None:
    """读取剪映导入任务状态。

    参数:
        package_path: 包含任务状态文件的剪映导入包目录。
    """
    try:
        state = get_jianying_task_state(package_path)
    except JianyingTaskError as exc:
        typer.echo(f"读取剪映任务状态失败: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(state, ensure_ascii=False, indent=2))
