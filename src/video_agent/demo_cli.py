from __future__ import annotations

import json
import tempfile
from pathlib import Path

import typer

from video_agent.demos.aliyun_fun_asr import (
    FunAsrDemoClient,
    FunAsrDemoConfig,
    find_transcription_url,
)
from video_agent.demos.aliyun_liveportrait import (
    LivePortraitDemoClient,
    LivePortraitDemoConfig,
)
from video_agent.demos.xfyun_hakka import (
    XfyunDialectDemoClient,
    XfyunDialectDemoConfig,
    convert_to_xfyun_pcm,
)


app = typer.Typer(help="SuperAgent 外部能力方案验证 DEMO。")


def _write_json(path: Path, data: dict) -> Path:
    """写入 UTF-8 JSON 文件。

    参数:
        path: 输出 JSON 文件路径。
        data: 待写入数据。

    返回:
        已写入的绝对路径。

    异常:
        OSError: 输出目录或文件无法写入时抛出。
    """
    target = path.expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


@app.command("hakka-asr")
def hakka_asr(
    input_path: Path = typer.Argument(..., help="待识别的音视频文件或 16k PCM 文件。"),
    output: Path = typer.Option(Path("hakka-asr-result.json"), help="识别结果 JSON 输出路径。"),
    input_is_pcm: bool = typer.Option(False, help="输入是否已经是 16k/16bit/单声道 PCM。"),
) -> None:
    """运行讯飞方言大模型客家话识别 DEMO。

    参数:
        input_path: 待识别音视频文件；默认会先转换为讯飞要求的 PCM。
        output: 识别结果 JSON 输出路径。
        input_is_pcm: 输入是否已经符合讯飞 PCM 要求。
    """
    config = XfyunDialectDemoConfig.from_env()
    client = XfyunDialectDemoClient(config)
    if input_is_pcm:
        result = client.transcribe_pcm(input_path)
    else:
        with tempfile.TemporaryDirectory(prefix="superagent-hakka-asr-") as temp_dir:
            pcm = convert_to_xfyun_pcm(input_path, Path(temp_dir) / "audio.pcm")
            result = client.transcribe_pcm(pcm)
    target = _write_json(output, result)
    typer.echo(f"客家话识别 DEMO 完成：{target}")
    typer.echo(result["text"])


@app.command("fun-asr-submit")
def fun_asr_submit(
    file_url: str = typer.Argument(..., help="公网可访问的普通话单人口播音视频 URL。"),
    model: str = typer.Option("fun-asr", help="Fun-ASR 模型 ID。"),
    output: Path = typer.Option(Path("fun-asr-submit.json"), help="任务提交 JSON 输出路径。"),
) -> None:
    """提交阿里云 Fun-ASR 普通话单人口播转写任务。

    参数:
        file_url: 公网可访问的普通话单人口播音视频 URL。
        model: Fun-ASR 模型 ID。
        output: 任务提交 JSON 输出路径。
    """
    client = FunAsrDemoClient(FunAsrDemoConfig.from_env())
    result = client.submit(file_url, model)
    target = _write_json(output, result)
    typer.echo(f"Fun-ASR 任务已提交：{target}")
    task_id = result.get("output", {}).get("task_id")
    if task_id:
        typer.echo(f"task_id={task_id}")


@app.command("fun-asr-query")
def fun_asr_query(
    task_id: str = typer.Argument(..., help="阿里云 Fun-ASR 异步任务 ID。"),
    output: Path = typer.Option(Path("fun-asr-query.json"), help="任务查询 JSON 输出路径。"),
    transcription_output: Path = typer.Option(
        Path("fun-asr-transcription.json"),
        help="完整转写 JSON 输出路径。",
    ),
) -> None:
    """查询阿里云 Fun-ASR 任务并在成功后下载完整转写。

    参数:
        task_id: 提交任务时返回的异步任务 ID。
        output: 任务查询 JSON 输出路径。
        transcription_output: 任务成功后的完整转写 JSON 输出路径。
    """
    client = FunAsrDemoClient(FunAsrDemoConfig.from_env())
    result = client.query_task(task_id)
    target = _write_json(output, result)
    typer.echo(f"Fun-ASR 任务查询完成：{target}")
    transcription_url = find_transcription_url(result)
    if transcription_url:
        transcription = client.download_transcription(transcription_url)
        transcription_target = _write_json(transcription_output, transcription)
        typer.echo(f"Fun-ASR 完整转写已保存：{transcription_target}")
    else:
        status = result.get("output", {}).get("task_status", "UNKNOWN")
        typer.echo(f"当前任务状态：{status}，尚无可下载的转写结果")


@app.command("avatar-detect")
def avatar_detect(
    image_url: str = typer.Argument(..., help="公网可访问的人像图片 URL。"),
    output: Path = typer.Option(Path("avatar-detect-result.json"), help="检测结果 JSON 输出路径。"),
) -> None:
    """运行阿里云 LivePortrait 人像检测 DEMO。

    参数:
        image_url: 公网可访问的人像图片 URL。
        output: 检测结果 JSON 输出路径。
    """
    client = LivePortraitDemoClient(LivePortraitDemoConfig.from_env())
    result = client.detect_image(image_url)
    target = _write_json(output, result)
    typer.echo(f"人像检测 DEMO 完成：{target}")


@app.command("avatar-submit")
def avatar_submit(
    image_url: str = typer.Option(..., help="已通过检测的人像图片公网 URL。"),
    audio_url: str = typer.Option(..., help="包含清晰人声的音频公网 URL。"),
    template_id: str = typer.Option("calm", help="动作模板：normal、calm 或 active。"),
    output: Path = typer.Option(Path("avatar-submit-result.json"), help="提交结果 JSON 输出路径。"),
) -> None:
    """提交阿里云 LivePortrait 口播数字人生成 DEMO。

    参数:
        image_url: 已通过检测的人像图片公网 URL。
        audio_url: 包含清晰人声的音频公网 URL。
        template_id: 动作模板。
        output: 提交结果 JSON 输出路径。
    """
    client = LivePortraitDemoClient(LivePortraitDemoConfig.from_env())
    result = client.submit_video(image_url, audio_url, template_id)
    target = _write_json(output, result)
    typer.echo(f"口播数字人任务已提交：{target}")
    task_id = result.get("output", {}).get("task_id")
    if task_id:
        typer.echo(f"task_id={task_id}")


@app.command("avatar-query")
def avatar_query(
    task_id: str = typer.Argument(..., help="阿里云异步任务 ID。"),
    output: Path = typer.Option(Path("avatar-query-result.json"), help="查询结果 JSON 输出路径。"),
) -> None:
    """查询阿里云 LivePortrait 口播数字人生成结果。

    参数:
        task_id: 阿里云异步任务 ID。
        output: 查询结果 JSON 输出路径。
    """
    client = LivePortraitDemoClient(LivePortraitDemoConfig.from_env())
    result = client.query_task(task_id)
    target = _write_json(output, result)
    typer.echo(f"口播数字人任务查询完成：{target}")


def main() -> None:
    """启动 SuperAgent 外部能力方案验证 DEMO 命令。"""
    app()


if __name__ == "__main__":
    main()
