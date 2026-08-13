from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path


class JianyingAutomationError(RuntimeError):
    """表示剪映 UI 自动化操作失败。"""


@dataclass(frozen=True)
class JianyingWindow:
    """描述可由 UI Automation 访问的剪映窗口。"""

    handle: int
    title: str
    control_type: str
    visible: bool
    enabled: bool


@dataclass(frozen=True)
class JianyingAutomationReport:
    """描述剪映 UI 自动化运行环境检查结果。"""

    version: str
    window_width: int
    window_height: int
    display_scale_percent: int
    input_desktop_available: bool
    compatible: bool
    issues: tuple[str, ...]


def _evidence(
    operation: str, verification: str, **details: object
) -> dict[str, object]:
    """构造可写入任务状态的 UI 自动化操作证据。

    参数:
        operation: 当前 UI 自动化操作名称。
        verification: 结果验证级别。
        details: 操作产生的可观测证据。

    返回:
        包含操作名称、验证级别和证据明细的字典。
    """
    return {"operation": operation, "verification": verification, "evidence": details}


def _control_count(editor, prefixes: tuple[str, ...]) -> int:
    """统计剪映编辑器中匹配类名前缀的可访问控件数量。

    参数:
        editor: 当前剪映编辑器 UI Automation 窗口。
        prefixes: 需要统计的控件类名前缀。

    返回:
        当前可访问性树中匹配的控件数量；无法读取时返回零。
    """
    try:
        return sum(
            control.element_info.class_name.startswith(prefixes)
            for control in editor.descendants()
        )
    except Exception:
        return 0


def _change_verification(before: int, after: int, fallback: bool = False) -> str:
    """根据控件数量变化和坐标兜底情况确定验证级别。

    参数:
        before: 操作前可访问控件数量。
        after: 操作后可访问控件数量。
        fallback: 操作是否依赖坐标兜底。

    返回:
        使用坐标兜底时始终返回 `coordinate_fallback`；否则按控件变化返回验证级别。
    """
    if fallback:
        return "coordinate_fallback"
    if after != before:
        return "verified"
    return "observed"


def _observe_control_count_change(
    prefixes: tuple[str, ...], before: int, timeout: float = 2.0
) -> int:
    """短时等待剪映可访问控件数量变化。

    参数:
        prefixes: 需要观察的控件类名前缀。
        before: 操作前的控件数量。
        timeout: 等待控件数量变化的最长秒数。

    返回:
        观察到变化时返回变化后的数量；超时后返回最后一次观察值。
    """
    deadline = time.monotonic() + max(0, timeout)
    after = before
    while True:
        after = _control_count(_jianying_editor(), prefixes)
        if after != before or time.monotonic() >= deadline:
            return after
        time.sleep(min(0.2, max(0, deadline - time.monotonic())))


def _is_jianying_process(process_id: int) -> bool:
    """判断进程是否为剪映专业版。

    参数:
        process_id: 需要检查的 Windows 进程 ID。

    返回:
        进程可执行文件名为 `JianyingPro.exe` 时返回 True。
    """
    try:
        import psutil

        return Path(psutil.Process(process_id).exe()).name.lower() == "jianyingpro.exe"
    except Exception:
        return False


def _jianying_editor():
    """获取当前剪映编辑器窗口。

    返回:
        当前剪映编辑器 UI Automation 窗口。

    异常:
        JianyingAutomationError: 当前没有打开剪映编辑器时抛出。
    """
    from pywinauto import Desktop

    try:
        return next(
            window
            for window in Desktop(backend="uia").windows()
            if _is_jianying_process(window.element_info.process_id)
            and window.element_info.class_name.startswith("MainWindow_")
        )
    except StopIteration as exc:
        raise JianyingAutomationError("当前没有打开剪映编辑器") from exc


def _activate_editor(attempts: int = 3, interval: float = 0.5):
    """激活当前剪映编辑器并返回窗口。

    参数:
        attempts: 最多尝试激活窗口的次数。
        interval: 每次激活尝试后的等待秒数。

    返回:
        已验证处于前台的剪映编辑器窗口。

    异常:
        JianyingAutomationError: 当前没有打开剪映编辑器或有限重试后仍无法激活时抛出。
    """
    import win32gui
    from pywinauto import mouse

    if not _input_desktop_available():
        raise JianyingAutomationError("当前 Windows 输入桌面不可用，无法激活剪映编辑器")
    for _ in range(attempts):
        editor = _jianying_editor()
        rectangle = editor.rectangle()
        try:
            editor.set_focus()
        except Exception:
            pass
        # Windows 可能拒绝后台进程直接调用 SetForegroundWindow，点击标题栏作为兼容兜底。
        mouse.click(coords=(rectangle.mid_point().x, rectangle.top + 25))
        time.sleep(interval)
        if win32gui.GetForegroundWindow() == editor.handle:
            return editor
    raise JianyingAutomationError(f"尝试 {attempts} 次后仍无法将剪映编辑器切换到前台")


def _input_desktop_available() -> bool:
    """检查当前进程是否能够访问 Windows 输入桌面。

    返回:
        能打开当前输入桌面且存在可交互前台窗口时返回 True，否则返回 False。
    """
    import ctypes

    user32 = ctypes.windll.user32
    desktop = user32.OpenInputDesktop(0, False, 0x0100)
    if not desktop:
        return False
    try:
        # 非交互会话可能能打开输入桌面，但前台句柄为 0，pywinauto 此时无法发送输入。
        return bool(user32.GetForegroundWindow())
    finally:
        user32.CloseDesktop(desktop)


def _file_version(path: Path) -> str:
    """读取 Windows 可执行文件版本。

    参数:
        path: 需要读取版本信息的可执行文件路径。

    返回:
        四段式文件版本；无法读取时返回 `unknown`。
    """
    try:
        import win32api

        info = win32api.GetFileVersionInfo(str(path), "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return "unknown"


def _display_scale_percent(window_handle: int) -> int:
    """读取指定窗口所在显示器的缩放比例。

    参数:
        window_handle: 需要检查的 Windows 窗口句柄。

    返回:
        以百分比表示的 Windows 显示缩放比例。
    """
    import ctypes

    return round(ctypes.windll.user32.GetDpiForWindow(window_handle) / 96 * 100)


def check_jianying_automation_environment(
    min_width: int = 1200,
    min_height: int = 700,
    supported_versions: tuple[str, ...] = ("10.7",),
    supported_scales: tuple[int, ...] = (100, 150),
) -> JianyingAutomationReport:
    """检查剪映 UI 自动化所需的版本、窗口、缩放和输入桌面条件。

    参数:
        min_width: 剪映编辑器允许的最小窗口宽度。
        min_height: 剪映编辑器允许的最小窗口高度。
        supported_versions: 已验证兼容的剪映版本前缀；传入空元组表示不限制版本。
        supported_scales: 已通过真实自动化验证的 Windows 显示缩放百分比。

    返回:
        包含各项环境数据和兼容性问题的结构化报告。

    异常:
        JianyingAutomationError: 当前没有打开剪映编辑器或无法读取进程信息时抛出。
    """
    import psutil

    editor = _jianying_editor()
    rectangle = editor.rectangle()
    try:
        process_path = Path(psutil.Process(editor.element_info.process_id).exe())
        version = _file_version(process_path)
        scale = _display_scale_percent(editor.handle)
    except Exception as exc:
        raise JianyingAutomationError(f"无法读取剪映自动化环境: {exc}") from exc
    available = _input_desktop_available()
    issues: list[str] = []
    if rectangle.width() < min_width or rectangle.height() < min_height:
        issues.append(f"剪映窗口尺寸至少需要 {min_width}x{min_height}")
    if scale not in supported_scales:
        issues.append(f"当前 Windows 显示缩放为 {scale}%，已验证缩放为 {supported_scales}")
    if not available:
        issues.append("当前 Windows 输入桌面不可用")
    if supported_versions and not any(version.startswith(item) for item in supported_versions):
        issues.append(f"剪映版本 {version} 未经过验证")
    return JianyingAutomationReport(
        version, rectangle.width(), rectangle.height(), scale, available, not issues, tuple(issues)
    )


def _capture_failure_screenshot(operation: str, screenshot_dir: Path | None) -> Path | None:
    """保存关键操作失败时的桌面截图。

    参数:
        operation: 失败操作名称，用于生成截图文件名。
        screenshot_dir: 截图保存目录；未提供时使用当前目录下的 `output/jianying-failures`。

    返回:
        截图保存成功时返回文件路径，截图能力不可用时返回 None。
    """
    try:
        from PIL import ImageGrab

        directory = (screenshot_dir or Path("output/jianying-failures")).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{operation}-{time.strftime('%Y%m%d-%H%M%S')}.png"
        ImageGrab.grab().save(path)
        return path
    except Exception:
        return None


def _operation_error(operation: str, exc: Exception, screenshot_dir: Path | None) -> JianyingAutomationError:
    """构造包含失败截图位置的剪映自动化异常。

    参数:
        operation: 失败操作名称。
        exc: 原始异常。
        screenshot_dir: 失败截图保存目录。

    返回:
        可供调用方抛出的剪映自动化异常。
    """
    screenshot = _capture_failure_screenshot(operation, screenshot_dir)
    suffix = f"，失败截图: {screenshot}" if screenshot else ""
    return JianyingAutomationError(f"{operation}失败: {exc}{suffix}")


def _click_top_tab(editor, index: int) -> bool:
    """点击剪映编辑器顶部功能标签。

    参数:
        editor: 当前剪映编辑器 UI Automation 窗口。
        index: 从零开始的功能标签序号。

    返回:
        使用窗口相对坐标兜底点击时返回 True，否则返回 False。
    """
    from pywinauto import mouse

    tabs = [control for control in editor.descendants() if control.element_info.class_name.startswith("NewTabItem_")]
    if len(tabs) > index:
        tabs[index].click_input()
        fallback = False
    else:
        # 剪映 QML 可访问性树偶尔仅暴露根节点，使用已验证的窗口相对坐标兜底。
        mouse.click(coords=(editor.rectangle().left + 50 + index * 73, editor.rectangle().top + 80))
        fallback = True
    time.sleep(0.5)
    return fallback


def inspect_jianying_windows() -> list[dict[str, object]]:
    """枚举当前可由 UI Automation 访问的剪映窗口。

    返回:
        剪映窗口基础信息列表。

    异常:
        JianyingAutomationError: 未安装自动化依赖或无法枚举窗口时抛出。
    """
    try:
        from pywinauto import Desktop
    except ImportError as exc:
        raise JianyingAutomationError("未安装 pywinauto，请安装 automation 可选依赖") from exc

    try:
        windows = [
            JianyingWindow(
                handle=window.handle,
                title=window.window_text(),
                control_type=window.element_info.control_type,
                visible=window.is_visible(),
                enabled=window.is_enabled(),
            )
            for window in Desktop(backend="uia").windows()
            if _is_jianying_process(window.element_info.process_id)
        ]
    except Exception as exc:
        raise JianyingAutomationError(f"无法枚举剪映窗口: {exc}") from exc
    return [asdict(window) for window in windows]


def open_jianying_project(project_name: str, timeout: float = 20, screenshot_dir: Path | None = None) -> None:
    """从剪映主页按名称打开唯一匹配的本地草稿。

    参数:
        project_name: 需要打开的本地草稿名称。
        timeout: 等待剪映编辑器打开的最长秒数。
        screenshot_dir: 关键操作失败截图目录；未提供时使用默认目录。

    异常:
        JianyingAutomationError: 不在主页、项目匹配数量异常或打开超时时抛出。
    """
    try:
        from pywinauto import Desktop
    except ImportError as exc:
        raise JianyingAutomationError("未安装 pywinauto，请安装 automation 可选依赖") from exc

    try:
        desktop = Desktop(backend="uia")
        home = next(
            window
            for window in desktop.windows()
            if _is_jianying_process(window.element_info.process_id)
            and window.element_info.class_name.startswith("HomePage_")
        )
        search = next(control for control in home.descendants() if control.element_info.control_type == "Edit")
        search.set_edit_text(project_name)
        time.sleep(1)
        items = [
            control
            for control in home.descendants()
            if control.element_info.class_name.startswith("HomePageOpenProjectItem_")
        ]
        if len(items) != 1:
            raise JianyingAutomationError(f"草稿名称应唯一匹配，当前匹配数量: {len(items)}")
        mouse_area = next(
            control for control in items[0].descendants() if control.element_info.class_name == "QQuickMouseArea"
        )
        mouse_area.double_click_input()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(
                _is_jianying_process(window.element_info.process_id)
                and window.element_info.class_name.startswith("MainWindow_")
                for window in desktop.windows()
            ):
                return
            time.sleep(0.5)
    except Exception as exc:
        raise _operation_error("打开剪映草稿", exc, screenshot_dir) from exc
    exc = JianyingAutomationError("等待剪映编辑器打开超时")
    raise _operation_error("打开剪映草稿", exc, screenshot_dir) from exc


def import_jianying_media(
    files: list[Path], timeout: float = 30, screenshot_dir: Path | None = None
) -> dict[str, object]:
    """将本地媒体文件批量导入当前剪映草稿素材库。

    参数:
        files: 需要导入的视频、音频或图片文件路径。
        timeout: 等待文件选择框和导入完成的最长秒数。
        screenshot_dir: 关键操作失败截图目录；未提供时使用默认目录。

    异常:
        JianyingAutomationError: 文件缺失、剪映编辑器不可用或导入失败时抛出。

    返回:
        包含文件框关闭状态和素材控件数量变化的结构化证据。
    """
    missing = [path for path in files if not path.resolve().is_file()]
    if missing:
        raise JianyingAutomationError(f"待导入媒体文件不存在: {missing[0]}")
    try:
        from pywinauto import Desktop, mouse
    except ImportError as exc:
        raise JianyingAutomationError("未安装 pywinauto，请安装 automation 可选依赖") from exc

    try:
        editor = _activate_editor()
        tab_fallback = _click_top_tab(editor, 0)
        before = _control_count(editor, ("MediaInfoView_", "LocalImportAudioInfoView_"))
        buttons = [
            control
            for control in editor.descendants()
            if control.element_info.class_name.startswith("SubtitlesImportItem_")
        ]
        if buttons:
            buttons[0].click_input()
        else:
            rectangle = editor.rectangle()
            mouse.click(coords=(rectangle.left + 235, rectangle.top + 157))
        fallback_used = tab_fallback or not buttons
        dialog = Desktop(backend="win32").window(title="请选择媒体资源")
        dialog.wait("visible", timeout=timeout)
        # 标准文件框支持使用双引号包裹多个绝对路径进行批量导入。
        value = " ".join(f'"{path.resolve()}"' for path in files)
        dialog.child_window(control_id=1148, class_name="Edit").set_edit_text(value)
        dialog.child_window(control_id=1, class_name="Button").click_input()
        dialog.wait_not("visible", timeout=timeout)
        after = _observe_control_count_change(
            ("MediaInfoView_", "LocalImportAudioInfoView_"), before, min(timeout, 2)
        )
        return _evidence(
            "import_media",
            _change_verification(before, after, fallback_used),
            file_dialog_closed=True,
            material_controls_before=before,
            material_controls_after=after,
            coordinate_fallback=fallback_used,
        )
    except Exception as exc:
        raise _operation_error("导入剪映媒体文件", exc, screenshot_dir) from exc


def _subtitle_import_point(editor) -> tuple[int, int]:
    """返回剪映 10.7 文本面板中“导入本地字幕”卡片中心坐标。

    参数:
        editor: 当前剪映编辑器 UI Automation 窗口。

    返回:
        基于编辑器窗口左上角计算的桌面绝对坐标。
    """
    rectangle = editor.rectangle()
    return rectangle.left + 240, rectangle.top + 413


def import_jianying_subtitle(
    path: Path, timeout: float = 30, screenshot_dir: Path | None = None
) -> dict[str, object]:
    """将本地字幕文件导入当前剪映草稿时间线。

    参数:
        path: 需要导入的 SRT、ASS 或 LRC 字幕路径。
        timeout: 等待文件选择框和导入完成的最长秒数。
        screenshot_dir: 关键操作失败截图目录；未提供时使用默认目录。

    异常:
        JianyingAutomationError: 字幕缺失、剪映编辑器不可用或导入失败时抛出。

    返回:
        包含文件框关闭状态和字幕卡片数量变化的结构化证据。
    """
    path = path.resolve()
    if not path.is_file():
        raise JianyingAutomationError(f"字幕文件不存在: {path}")
    try:
        from pywinauto import Desktop, mouse

        editor = _activate_editor()
        _click_top_tab(editor, 2)
        before = _control_count(editor, ("OnlineEffectItemView_",))
        cards = [
            control
            for control in editor.descendants()
            if control.element_info.class_name.startswith("OnlineEffectItemView_")
        ]
        if cards:
            rectangle = cards[0].rectangle()
            point = (rectangle.left + 2 * (rectangle.width() + 24) + rectangle.width() // 2, rectangle.mid_point().y)
        else:
            point = _subtitle_import_point(editor)
        # “导入本地字幕”卡片在剪映 10.7 中可能不暴露独立 UIA 节点。
        mouse.click(coords=point)
        dialog = Desktop(backend="win32").window(title="请选择媒体资源")
        dialog.wait("visible", timeout=timeout)
        dialog.child_window(control_id=1148, class_name="Edit").set_edit_text(str(path))
        dialog.child_window(control_id=1, class_name="Button").click_input()
        dialog.wait_not("visible", timeout=timeout)
        after = _observe_control_count_change(("OnlineEffectItemView_",), before, min(timeout, 2))
        return _evidence(
            "import_subtitle",
            _change_verification(before, after, fallback=True),
            file_dialog_closed=True,
            subtitle_controls_before=before,
            subtitle_controls_after=after,
            coordinate_fallback=True,
        )
    except Exception as exc:
        raise _operation_error("导入剪映字幕", exc, screenshot_dir) from exc


def _single_material_fallback_points() -> tuple[
    tuple[tuple[int, int], tuple[int, int]],
    tuple[tuple[int, int], tuple[int, int]],
]:
    """返回1920×1080剪映10.7单素材卡片的悬停与加号坐标。

    返回:
        视频与音频素材卡片各自的窗口相对悬停坐标和加号坐标。
    """
    return ((266, 285), (337, 325)), ((470, 493), (539, 530))


def assemble_jianying_timeline(
    screenshot_dir: Path | None = None,
    video_clip_count: int = 1,
    audio_clip_count: int = 1,
) -> dict[str, object]:
    """清空当前剪映草稿时间线，并依次加入最近导入的视频和音频片段。

    参数:
        screenshot_dir: 关键操作失败截图目录；未提供时使用默认目录。
        video_clip_count: 需要按素材库顺序加入时间线的视频片段数量。
        audio_clip_count: 需要按素材库顺序加入时间线的音频片段数量。

    异常:
        JianyingAutomationError: 剪映编辑器不可用、素材不足或操作失败时抛出。

    返回:
        包含时间线控件数量变化和素材添加方式的结构化证据。
    """
    if video_clip_count <= 0 or audio_clip_count < 0:
        raise JianyingAutomationError("视频片段数量必须大于零且音频片段数量不能小于零")
    try:
        from pywinauto import Desktop, keyboard, mouse

        desktop, editor = Desktop(backend="uia"), _activate_editor()
        rectangle = editor.rectangle()
        timeline_prefixes = ("Timeline", "Track", "Segment")
        before = _control_count(editor, timeline_prefixes)
        # 清空时间线需要先用坐标定位时间线区域，因此本步骤始终包含坐标操作。
        fallback_used = True
        # 点击时间线区域后全选删除，仅清理当前打开草稿的时间线内容。
        mouse.click(coords=(rectangle.left + 300, rectangle.bottom - 120))
        keyboard.send_keys("^a")
        keyboard.send_keys("{DELETE}")
        time.sleep(1)

        _click_top_tab(editor, 0)
        fallback_points = _single_material_fallback_points()
        groups = (
            ("MediaInfoView_", video_clip_count),
            ("LocalImportAudioInfoView_", audio_clip_count),
        )
        for index, (prefix, count) in enumerate(groups):
            if count == 0:
                continue
            editor = next(
                window
                for window in desktop.windows()
                if _is_jianying_process(window.element_info.process_id)
                and window.element_info.class_name.startswith("MainWindow_")
            )
            materials = [control for control in editor.descendants() if control.element_info.class_name.startswith(prefix)]
            if len(materials) < count:
                # 剪映 10.7 偶尔不暴露 QML 素材节点，仅在 1920x1080 已验证窗口中使用卡片坐标兜底。
                if count != 1:
                    raise JianyingAutomationError(
                        f"剪映未暴露足够素材控件，无法可靠组装 {count} 个片段: {prefix}"
                    )
                if rectangle.width() != 1920 or rectangle.height() != 1080:
                    raise JianyingAutomationError(
                        f"剪映未暴露素材控件，且窗口不是 1920x1080: {prefix}"
                    )
                hover, add = fallback_points[index]
                fallback_used = True
                mouse.move(coords=(rectangle.left + hover[0], rectangle.top + hover[1]))
                time.sleep(0.5)
                mouse.click(coords=(rectangle.left + add[0], rectangle.top + add[1]))
                time.sleep(1)
                continue
            for material in materials[-count:]:
                point = material.rectangle().mid_point()
                mouse.move(coords=(point.x, point.y))
                time.sleep(0.5)
                buttons = [
                    control
                    for control in editor.descendants()
                    if control.element_info.class_name == "QQuickRectangle"
                    and material.rectangle().left <= control.rectangle().left
                    and control.rectangle().right <= material.rectangle().right
                    and material.rectangle().top <= control.rectangle().top
                    and control.rectangle().bottom <= material.rectangle().bottom
                ]
                if not buttons:
                    raise JianyingAutomationError(f"剪映素材卡片缺少添加按钮: {prefix}")
                buttons[0].click_input()
                time.sleep(1)
        after = _observe_control_count_change(timeline_prefixes, before)
        return _evidence(
            "assemble_timeline",
            _change_verification(before, after, fallback_used),
            timeline_controls_before=before,
            timeline_controls_after=after,
            coordinate_fallback=fallback_used,
            video_clip_count=video_clip_count,
            audio_clip_count=audio_clip_count,
        )
    except Exception as exc:
        raise _operation_error("组装剪映时间线", exc, screenshot_dir) from exc


def add_jianying_subtitle_to_timeline(screenshot_dir: Path | None = None) -> dict[str, object]:
    """将当前本地字幕库中的第一份字幕加入剪映时间线。

    参数:
        screenshot_dir: 关键操作失败截图目录；未提供时使用默认目录。

    异常:
        JianyingAutomationError: 剪映编辑器不可用或添加字幕失败时抛出。

    返回:
        包含时间线控件数量变化和坐标兜底标记的结构化证据。
    """
    try:
        from pywinauto import Desktop, mouse

        editor = _activate_editor()
        rectangle = editor.rectangle()
        timeline_prefixes = ("Timeline", "Track", "Segment")
        before = _control_count(editor, timeline_prefixes)
        # 剪映 10.7 的 QML 字幕卡片不暴露 UIA 节点，使用相对窗口位置切换文本面板。
        mouse.click(coords=(rectangle.left + 195, rectangle.top + 85))
        time.sleep(1)
        # 本地字幕位于导入卡片下方，先滚动面板使其完整露出。
        mouse.move(coords=(rectangle.left + 235, rectangle.top + 500))
        mouse.scroll(coords=(rectangle.left + 235, rectangle.top + 500), wheel_dist=-5)
        time.sleep(1)
        # 悬停本地字幕卡片后，卡片右下角出现“添加到轨道”按钮。
        point = (rectangle.left + 235, rectangle.top + 520)
        mouse.move(coords=point)
        time.sleep(0.5)
        mouse.click(coords=(rectangle.left + 274, rectangle.top + 559))
        time.sleep(1)
        if Desktop(backend="win32").window(title="请选择媒体资源").exists():
            raise JianyingAutomationError("字幕上轨误打开了文件选择框")
        after = _observe_control_count_change(timeline_prefixes, before)
        return _evidence(
            "add_subtitle",
            _change_verification(before, after, fallback=True),
            timeline_controls_before=before,
            timeline_controls_after=after,
            coordinate_fallback=True,
        )
    except Exception as exc:
        raise _operation_error("将剪映字幕加入时间线", exc, screenshot_dir) from exc
