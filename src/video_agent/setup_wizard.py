from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import BOTH, BOTTOM, LEFT, RIGHT, Canvas, StringVar, Tk, filedialog, messagebox
from tkinter import ttk

from video_agent.runtime import (
    DesktopConfig,
    app_data_dir,
    cherry_studio_config,
    load_desktop_config,
    save_desktop_config,
    write_cherry_studio_config,
)


BAILIAN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MIMO_BASE_URL = "https://api.xiaomimimo.com/v1"
OFFLINE_PROVIDER = "完全本地，不使用云端 AI"
BAILIAN_PROVIDER = "阿里云百炼（推荐）"
MIMO_PROVIDER = "小米 MiMo"
PROVIDER_OPTIONS = (OFFLINE_PROVIDER, BAILIAN_PROVIDER, MIMO_PROVIDER)
WHISPER_OPTIONS = {
    "暂不启用": None,
    "标准识别（推荐，约 500MB）": "small",
    "高质量识别（约 1.6GB）": "large-v3-turbo",
}


def configured_whisper_model(model_name: str | None) -> str | None:
    """返回可供转录器加载的语音模型名称或本地目录。

    参数:
        model_name: 用户选择的 faster-whisper 模型名称。

    返回:
        已下载模型的本地目录；模型未下载时返回模型名称；未启用时返回空值。
    """
    if model_name is None:
        return None
    target = app_data_dir() / "models" / "whisper" / model_name
    return str(target) if (target / "model.bin").is_file() else model_name


def provider_defaults(provider: str) -> dict[str, str | None]:
    """返回首次向导中模型供应商的默认配置。

    参数:
        provider: 供应商选项名称。

    返回:
        文本与视觉模型地址及模型名称。
    """
    if provider == BAILIAN_PROVIDER:
        return {
            "provider_id": "bailian",
            "base_url": BAILIAN_BASE_URL,
            "model": "qwen-plus",
            "vision_model": "qwen-vl-plus",
        }
    if provider == MIMO_PROVIDER:
        return {
            "provider_id": "mimo",
            "base_url": MIMO_BASE_URL,
            "model": "mimo-v2.5-pro",
            "vision_model": "mimo-v2.5-pro",
        }
    return {
        "provider_id": "none",
        "base_url": None,
        "model": None,
        "vision_model": None,
    }


def build_desktop_config(
    materials_dir: str,
    output_dir: str,
    finished_videos_dir: str,
    provider: str,
    api_key: str,
    whisper_label: str,
) -> DesktopConfig:
    """根据向导输入构建桌面配置。

    参数:
        materials_dir: 用户素材目录。
        output_dir: 用户输出目录。
        finished_videos_dir: 可选历史成片目录。
        provider: 用户选择的云模型供应商。
        api_key: 可选云模型 API Key。
        whisper_label: 用户选择的语音识别档位。

    返回:
        可直接保存的桌面安装版配置。

    异常:
        ValueError: 必填目录为空或云模型配置缺少 API Key 时抛出。
    """
    if not materials_dir.strip() or not output_dir.strip():
        raise ValueError("请选择素材文件夹和输出文件夹")
    cloud_enabled = provider != OFFLINE_PROVIDER
    if cloud_enabled and not api_key.strip():
        raise ValueError("使用云端 AI 时需要填写 API Key")
    defaults = provider_defaults(provider)
    key = api_key.strip() or None
    return DesktopConfig(
        materials_dir=Path(materials_dir),
        output_dir=Path(output_dir),
        finished_videos_dir=Path(finished_videos_dir) if finished_videos_dir.strip() else None,
        mode="cloud_model" if cloud_enabled else "offline",
        provider=defaults["provider_id"],
        model_base_url=defaults["base_url"] if cloud_enabled else None,
        model_api_key=key,
        model=defaults["model"] if cloud_enabled else None,
        vision_base_url=defaults["base_url"] if cloud_enabled else None,
        vision_api_key=key,
        vision_model=defaults["vision_model"] if cloud_enabled else None,
        allow_remote_visual_analysis=cloud_enabled,
        whisper_model=configured_whisper_model(WHISPER_OPTIONS[whisper_label]),
    )


def test_cloud_connection(provider: str, api_key: str) -> str:
    """测试所选云供应商的 OpenAI-compatible 文本模型连接。

    参数:
        provider: 用户选择的云模型供应商。
        api_key: 用户填写的云模型 API Key。

    返回:
        连接成功说明。

    异常:
        ValueError: API Key 为空时抛出。
        RuntimeError: HTTP 调用或响应解析失败时抛出。
    """
    if not api_key.strip():
        raise ValueError("请先填写 API Key")
    defaults = provider_defaults(provider)
    if not defaults["base_url"] or not defaults["model"]:
        raise ValueError("请先选择云模型供应商")
    payload = {
        "model": defaults["model"],
        "temperature": 0,
        "max_tokens": 8,
        "messages": [{"role": "user", "content": "仅回复 OK"}],
    }
    request = urllib.request.Request(
        f"{defaults['base_url']}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not result["choices"][0]["message"]["content"]:
            raise KeyError("empty content")
    except (OSError, urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError) as error:
        raise RuntimeError(f"{provider}连接测试失败: {error}") from error
    return "连接成功，可以使用云端素材理解。"


def download_whisper_model(model_name: str) -> Path:
    """下载 faster-whisper 模型到 SuperAgent 用户目录。

    参数:
        model_name: faster-whisper 模型名称。

    返回:
        模型下载目录。

    异常:
        RuntimeError: faster-whisper 未打包或模型下载失败时抛出。
    """
    target = app_data_dir() / "models" / "whisper" / model_name
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        from faster_whisper.utils import download_model

        download_model(model_name, output_dir=str(target))
    except Exception as error:
        raise RuntimeError(f"语音模型下载失败: {error}") from error
    return target


def open_cherry_studio_import() -> Path:
    """生成 Cherry Studio 配置并尝试打开一键导入协议。

    返回:
        已生成的 Cherry Studio MCP 配置文件路径。
    """
    path = write_cherry_studio_config()
    encoded = urllib.parse.quote(
        json.dumps(cherry_studio_config(), ensure_ascii=False, separators=(",", ":"))
    )
    webbrowser.open(f"cherrystudio://mcp/install?config={encoded}")
    return path


class SetupWizard:
    """提供面向小白用户的 SuperAgent 首次配置向导。"""

    def __init__(self, root: Tk) -> None:
        """初始化首次配置向导。

        参数:
            root: Tk 主窗口。
        """
        self.root = root
        self.root.title("SuperAgent 设置")
        self.root.geometry("780x560")
        self.root.minsize(700, 500)
        self.root.configure(background="#f3f3f3")
        self.materials = StringVar()
        self.output = StringVar()
        self.finished_videos = StringVar()
        self.provider = StringVar(value=OFFLINE_PROVIDER)
        self.api_key = StringVar()
        self.whisper = StringVar(value="暂不启用")
        self.status = StringVar(value="准备配置 SuperAgent")
        self._load_existing()
        self._build()

    def _load_existing(self) -> None:
        """加载已有桌面配置作为向导默认值。"""
        existing = load_desktop_config()
        if existing is None:
            documents = Path.home() / "Documents"
            self.materials.set(str(documents / "SuperAgent Materials"))
            self.output.set(str(documents / "SuperAgent Output"))
            return
        self.materials.set(str(existing.materials_dir))
        self.output.set(str(existing.output_dir))
        self.finished_videos.set(
            str(existing.finished_videos_dir) if existing.finished_videos_dir else ""
        )
        provider_labels = {"bailian": BAILIAN_PROVIDER, "mimo": MIMO_PROVIDER}
        self.provider.set(provider_labels.get(existing.provider, OFFLINE_PROVIDER))
        self.api_key.set(existing.model_api_key or "")
        configured_name = Path(existing.whisper_model).name if existing.whisper_model else None
        matching = next(
            (label for label, model in WHISPER_OPTIONS.items() if model == configured_name),
            "暂不启用",
        )
        self.whisper.set(matching)

    def _build(self) -> None:
        """构建 Windows 11 风格的向导控件。"""
        style = ttk.Style()
        style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"), background="#f3f3f3")
        style.configure("Sub.TLabel", font=("Segoe UI", 10), background="#f3f3f3")
        shell = ttk.Frame(self.root, padding=(28, 20, 28, 20))
        shell.pack(fill=BOTH, expand=True)
        actions = ttk.Frame(shell)
        actions.pack(side=BOTTOM, fill="x", pady=(14, 0))
        ttk.Label(actions, textvariable=self.status).pack(side=LEFT)
        ttk.Button(actions, text="保存并接入 Cherry Studio", command=self._save).pack(side=RIGHT)

        canvas = Canvas(shell, background="#f3f3f3", highlightthickness=0)
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=RIGHT, fill="y")
        canvas.pack(fill=BOTH, expand=True)
        outer = ttk.Frame(canvas)
        content_window = canvas.create_window((0, 0), window=outer, anchor="nw")
        outer.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(content_window, width=event.width),
        )

        ttk.Label(outer, text="欢迎使用 SuperAgent", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            text="完成以下设置后，即可在 Cherry Studio 中分析素材、生成粗剪并导入剪映。",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(4, 20))

        paths = ttk.LabelFrame(outer, text=" 1. 工作文件夹 ", padding=14)
        paths.pack(fill="x", pady=6)
        self._path_row(paths, "素材文件夹", self.materials, 0)
        self._path_row(paths, "输出文件夹", self.output, 1)
        self._path_row(paths, "历史成片文件夹（可选）", self.finished_videos, 2)
        ttk.Label(
            paths,
            text="用于学习你已有视频的画幅、时长和剪辑节奏，不会写入或修改。",
        ).grid(row=3, column=1, columnspan=2, sticky="w", pady=(0, 4))

        ai = ttk.LabelFrame(outer, text=" 2. AI 素材理解 ", padding=14)
        ai.pack(fill="x", pady=6)
        ttk.Label(ai, text="运行模式").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=5)
        provider = ttk.Combobox(
            ai,
            textvariable=self.provider,
            values=PROVIDER_OPTIONS,
            state="readonly",
            width=34,
        )
        provider.grid(row=0, column=1, sticky="ew", pady=5)
        provider.bind("<<ComboboxSelected>>", lambda _event: self._provider_changed())
        ttk.Label(ai, text="模型 API Key").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=5)
        self.api_entry = ttk.Entry(ai, textvariable=self.api_key, show="*", width=38)
        self.api_entry.grid(row=1, column=1, sticky="ew", pady=5)
        self.test_button = ttk.Button(ai, text="测试连接", command=self._test_connection)
        self.test_button.grid(row=1, column=2, padx=(10, 0), pady=5)
        ttk.Label(
            ai,
            text="启用云端 AI 后，会上传视频抽取的关键帧，不会上传完整视频。",
        ).grid(row=2, column=1, columnspan=2, sticky="w", pady=(2, 0))
        ai.columnconfigure(1, weight=1)

        speech = ttk.LabelFrame(outer, text=" 3. 语音识别 ", padding=14)
        speech.pack(fill="x", pady=6)
        ttk.Label(speech, text="本地语音模型").grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Combobox(
            speech,
            textvariable=self.whisper,
            values=tuple(WHISPER_OPTIONS),
            state="readonly",
            width=34,
        ).grid(row=0, column=1, sticky="ew")
        self.download_button = ttk.Button(speech, text="立即下载", command=self._download_model)
        self.download_button.grid(row=0, column=2, padx=(10, 0))
        speech.columnconfigure(1, weight=1)

        self._provider_changed()

    def _path_row(self, parent: ttk.LabelFrame, label: str, variable: StringVar, row: int) -> None:
        """构建带文件夹选择按钮的路径输入行。

        参数:
            parent: 路径区域父控件。
            label: 路径字段标签。
            variable: 保存路径文本的 Tk 变量。
            row: 控件所在网格行。
        """
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=5)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=5)
        ttk.Button(
            parent,
            text="浏览",
            command=lambda: self._choose_directory(variable),
        ).grid(row=row, column=2, padx=(10, 0), pady=5)
        parent.columnconfigure(1, weight=1)

    def _choose_directory(self, variable: StringVar) -> None:
        """打开目录选择器并更新指定字段。

        参数:
            variable: 待更新的 Tk 路径变量。
        """
        selected = filedialog.askdirectory(initialdir=variable.get() or str(Path.home()))
        if selected:
            variable.set(selected)

    def _provider_changed(self) -> None:
        """根据供应商选项切换 API Key 输入状态。"""
        enabled = self.provider.get() != OFFLINE_PROVIDER
        self.api_entry.configure(state="normal" if enabled else "disabled")
        self.test_button.configure(state="normal" if enabled else "disabled")

    def _test_connection(self) -> None:
        """在后台测试云模型连接并更新状态。"""
        provider = self.provider.get()
        self.status.set(f"正在测试 {provider} 连接...")
        self.test_button.configure(state="disabled")

        def run() -> None:
            """执行连接测试并安全回到 Tk 主线程更新界面。"""
            try:
                message = test_cloud_connection(provider, self.api_key.get())
                self.root.after(0, lambda text=message: self.status.set(text))
            except Exception as error:
                error_text = str(error)
                self.root.after(
                    0, lambda text=error_text: messagebox.showerror("连接失败", text)
                )
                self.root.after(0, lambda: self.status.set("连接测试失败"))
            finally:
                self.root.after(0, lambda: self.test_button.configure(state="normal"))

        threading.Thread(target=run, daemon=True).start()

    def _download_model(self) -> None:
        """在后台下载用户选择的本地语音模型。"""
        model = WHISPER_OPTIONS[self.whisper.get()]
        if model is None:
            messagebox.showinfo("无需下载", "当前已选择暂不启用语音识别。")
            return
        self.status.set(f"正在下载 {model}，请保持网络连接...")
        self.download_button.configure(state="disabled")

        def run() -> None:
            """执行语音模型下载并安全回到 Tk 主线程更新界面。"""
            try:
                path = download_whisper_model(model)
                success = f"语音模型已下载到 {path}"
                self.root.after(0, lambda text=success: self.status.set(text))
            except Exception as error:
                error_text = str(error)
                self.root.after(
                    0, lambda text=error_text: messagebox.showerror("下载失败", text)
                )
                self.root.after(0, lambda: self.status.set("语音模型下载失败，可稍后重试"))
            finally:
                self.root.after(0, lambda: self.download_button.configure(state="normal"))

        threading.Thread(target=run, daemon=True).start()

    def _save(self) -> None:
        """校验并保存配置，然后打开 Cherry Studio 导入入口。"""
        try:
            config = build_desktop_config(
                self.materials.get(),
                self.output.get(),
                self.finished_videos.get(),
                self.provider.get(),
                self.api_key.get(),
                self.whisper.get(),
            )
            save_desktop_config(config)
            cherry_path = open_cherry_studio_import()
        except Exception as error:
            messagebox.showerror("保存失败", str(error))
            return
        self.status.set("配置完成")
        messagebox.showinfo(
            "SuperAgent 已准备好",
            f"已生成 Cherry Studio 配置：\n{cherry_path}\n\n"
            "请在 Cherry Studio 中确认安装 SuperAgent MCP。",
        )


def main() -> None:
    """启动 SuperAgent 首次配置向导。"""
    root = Tk()
    SetupWizard(root)
    root.mainloop()


if __name__ == "__main__":
    main()
