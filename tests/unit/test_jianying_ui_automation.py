import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from video_agent.adapters.jianying import ui_automation


class FakeRectangle:
    """提供 UI 自动化测试所需的最小窗口矩形接口。"""

    left = 0
    top = 0

    def __init__(self, width: int = 1400, height: int = 900) -> None:
        """初始化测试窗口矩形。

        参数:
            width: 测试窗口宽度。
            height: 测试窗口高度。
        """
        self._width = width
        self._height = height
        self.right = self.left + width
        self.bottom = self.top + height

    def width(self) -> int:
        """返回测试窗口宽度。

        返回:
            测试窗口宽度。
        """
        return self._width

    def height(self) -> int:
        """返回测试窗口高度。

        返回:
            测试窗口高度。
        """
        return self._height

    def mid_point(self) -> SimpleNamespace:
        """返回测试窗口中心点。

        返回:
            包含横纵坐标的测试中心点。
        """
        return SimpleNamespace(x=self._width // 2, y=self._height // 2)


class FakeEditor:
    """提供 UI 自动化测试所需的最小剪映编辑器接口。"""

    handle = 42
    element_info = SimpleNamespace(process_id=7)

    def __init__(self, rectangle: FakeRectangle | None = None) -> None:
        """初始化测试编辑器。

        参数:
            rectangle: 测试窗口矩形。
        """
        self._rectangle = rectangle or FakeRectangle()
        self.focus_count = 0

    def rectangle(self) -> FakeRectangle:
        """返回测试窗口矩形。

        返回:
            测试窗口矩形。
        """
        return self._rectangle

    def set_focus(self) -> None:
        """记录一次窗口聚焦调用。"""
        self.focus_count += 1


def test_subtitle_import_point_matches_jianying_10_7_card() -> None:
    """验证字幕坐标兜底命中剪映10.7的本地字幕卡片中心。"""
    editor = FakeEditor(FakeRectangle(width=1920, height=1080))

    assert ui_automation._subtitle_import_point(editor) == (240, 413)


def test_single_video_fallback_points_match_jianying_10_7_card() -> None:
    """验证单视频坐标兜底命中剪映10.7素材卡片及其加号。"""
    video, _ = ui_automation._single_material_fallback_points()

    assert video == ((266, 285), (337, 325))


def test_activate_editor_retries_until_foreground(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证剪映窗口在有限次数内重试并确认进入前台。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    editor = FakeEditor()
    foreground = iter((0, 0, editor.handle))
    mouse = SimpleNamespace(click=lambda **_: None)
    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(mouse=mouse))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(GetForegroundWindow=lambda: next(foreground)))
    monkeypatch.setattr(ui_automation, "_jianying_editor", lambda: editor)
    monkeypatch.setattr(ui_automation, "_input_desktop_available", lambda: True)
    monkeypatch.setattr(ui_automation.time, "sleep", lambda _: None)

    assert ui_automation._activate_editor(attempts=3) is editor
    assert editor.focus_count == 3


def test_activate_editor_raises_after_finite_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证剪映窗口无法进入前台时在有限重试后明确失败。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    editor = FakeEditor()
    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(mouse=SimpleNamespace(click=lambda **_: None)))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(GetForegroundWindow=lambda: 1))
    monkeypatch.setattr(ui_automation, "_jianying_editor", lambda: editor)
    monkeypatch.setattr(ui_automation, "_input_desktop_available", lambda: True)
    monkeypatch.setattr(ui_automation.time, "sleep", lambda _: None)

    with pytest.raises(ui_automation.JianyingAutomationError, match="尝试 2 次"):
        ui_automation._activate_editor(attempts=2)


def test_activate_editor_rejects_inactive_desktop_before_mouse(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证无前台窗口的输入桌面会在发送鼠标事件前立即失败。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    mouse_calls: list[object] = []
    mouse = SimpleNamespace(click=lambda **kwargs: mouse_calls.append(kwargs))
    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(mouse=mouse))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(GetForegroundWindow=lambda: 0))
    monkeypatch.setattr(ui_automation, "_input_desktop_available", lambda: False)
    monkeypatch.setattr(
        ui_automation,
        "_jianying_editor",
        lambda: pytest.fail("输入桌面不可用时不应查询或激活剪映窗口"),
    )

    with pytest.raises(ui_automation.JianyingAutomationError, match="输入桌面不可用"):
        ui_automation._activate_editor(attempts=3)

    assert not mouse_calls


def test_input_desktop_requires_foreground_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证输入桌面句柄有效但前台窗口句柄为零时仍判定不可交互。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    closed: list[int] = []
    user32 = SimpleNamespace(
        OpenInputDesktop=lambda *_: 9,
        GetForegroundWindow=lambda: 0,
        CloseDesktop=lambda handle: closed.append(handle),
    )
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32), raising=False)

    assert not ui_automation._input_desktop_available()
    assert closed == [9]


def test_environment_report_lists_incompatible_conditions(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证环境检查以结构化报告返回所有不兼容条件。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    editor = FakeEditor(FakeRectangle(1000, 600))
    process = SimpleNamespace(exe=lambda: r"C:\JianyingPro.exe")
    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(Process=lambda _: process))
    monkeypatch.setattr(ui_automation, "_jianying_editor", lambda: editor)
    monkeypatch.setattr(ui_automation, "_file_version", lambda _: "11.0.0.0")
    monkeypatch.setattr(ui_automation, "_display_scale_percent", lambda _: 125)
    monkeypatch.setattr(ui_automation, "_input_desktop_available", lambda: False)

    report = ui_automation.check_jianying_automation_environment()

    assert not report.compatible
    assert report.display_scale_percent == 125
    assert len(report.issues) == 4


def test_environment_report_accepts_verified_150_percent_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证真实验收通过的 150% 显示缩放不会被拒绝。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    editor = FakeEditor()
    process = SimpleNamespace(exe=lambda: r"C:\JianyingPro.exe")
    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(Process=lambda _: process))
    monkeypatch.setattr(ui_automation, "_jianying_editor", lambda: editor)
    monkeypatch.setattr(ui_automation, "_file_version", lambda _: "10.7.0.14095")
    monkeypatch.setattr(ui_automation, "_display_scale_percent", lambda _: 150)
    monkeypatch.setattr(ui_automation, "_input_desktop_available", lambda: True)

    assert ui_automation.check_jianying_automation_environment().compatible


def test_operation_error_includes_failure_screenshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """验证关键操作异常包含失败截图路径。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
        tmp_path: pytest 提供的临时目录。
    """
    screenshot = tmp_path / "failure.png"
    monkeypatch.setattr(ui_automation, "_capture_failure_screenshot", lambda *_: screenshot)

    error = ui_automation._operation_error("导入素材", RuntimeError("boom"), tmp_path)

    assert str(screenshot) in str(error)


def test_change_verification_only_marks_control_change_verified() -> None:
    """验证只有可访问控件数量变化才会标记为已验证。"""
    assert ui_automation._change_verification(1, 2) == "verified"
    assert ui_automation._change_verification(1, 1) == "observed"
    assert ui_automation._change_verification(1, 1, fallback=True) == "coordinate_fallback"
    assert ui_automation._change_verification(1, 2, fallback=True) == "coordinate_fallback"


def test_click_top_tab_reports_coordinate_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证顶部标签缺少可访问控件时明确报告坐标兜底。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    editor = FakeEditor()
    editor.descendants = lambda: []
    clicks: list[tuple[int, int]] = []
    mouse = SimpleNamespace(click=lambda *, coords: clicks.append(coords))
    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(mouse=mouse))
    monkeypatch.setattr(ui_automation.time, "sleep", lambda _: None)

    assert ui_automation._click_top_tab(editor, 1) is True
    assert clicks == [(123, 80)]


def test_observe_control_count_change_returns_changed_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证控件数量观察器在变化出现后立即返回。

    参数:
        monkeypatch: pytest 提供的运行时替换工具。
    """
    counts = iter((1, 2))
    monkeypatch.setattr(ui_automation, "_jianying_editor", lambda: object())
    monkeypatch.setattr(ui_automation, "_control_count", lambda *_: next(counts))
    monkeypatch.setattr(ui_automation.time, "sleep", lambda _: None)

    assert ui_automation._observe_control_count_change(("MediaInfoView_",), 1) == 2


def test_assemble_timeline_uses_coordinates_only_when_material_controls_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证素材控件缺失时仅在已验证窗口尺寸使用相对坐标添加视频和音频。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。
    """
    editor = FakeEditor(FakeRectangle(1920, 1080))
    editor.descendants = lambda: []
    desktop = SimpleNamespace(windows=lambda: [editor])
    clicks: list[tuple[int, int]] = []
    moves: list[tuple[int, int]] = []
    mouse = SimpleNamespace(
        click=lambda *, coords: clicks.append(coords),
        move=lambda *, coords: moves.append(coords),
    )
    keyboard = SimpleNamespace(send_keys=lambda _: None)
    pywinauto = SimpleNamespace(Desktop=lambda **_: desktop, keyboard=keyboard, mouse=mouse)
    monkeypatch.setitem(sys.modules, "pywinauto", pywinauto)
    monkeypatch.setattr(ui_automation, "_activate_editor", lambda: editor)
    monkeypatch.setattr(ui_automation, "_is_jianying_process", lambda _: True)
    monkeypatch.setattr(ui_automation, "_click_top_tab", lambda *_: None)
    monkeypatch.setattr(ui_automation, "_observe_control_count_change", lambda prefixes, before: before)
    monkeypatch.setattr(ui_automation.time, "sleep", lambda _: None)
    editor.element_info.class_name = "MainWindow_Test"

    result = ui_automation.assemble_jianying_timeline()

    assert moves == [(266, 285), (470, 493)]
    assert clicks[-2:] == [(337, 325), (539, 530)]
    assert result["verification"] == "coordinate_fallback"
    assert result["evidence"]["coordinate_fallback"] is True


def test_assemble_timeline_rejects_multi_clip_coordinate_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证多个可编辑片段缺少素材控件时拒绝使用不可靠坐标兜底。

    参数:
        monkeypatch: pytest 提供的依赖替换工具。

    异常:
        JianyingAutomationError: 剪映未暴露足够素材控件时抛出。
    """
    editor = FakeEditor(FakeRectangle(1920, 1080))
    editor.descendants = lambda: []
    editor.element_info.class_name = "MainWindow_Test"
    desktop = SimpleNamespace(windows=lambda: [editor])
    mouse = SimpleNamespace(click=lambda **_: None, move=lambda **_: None)
    keyboard = SimpleNamespace(send_keys=lambda _: None)
    monkeypatch.setitem(
        sys.modules,
        "pywinauto",
        SimpleNamespace(Desktop=lambda **_: desktop, keyboard=keyboard, mouse=mouse),
    )
    monkeypatch.setattr(ui_automation, "_activate_editor", lambda: editor)
    monkeypatch.setattr(ui_automation, "_is_jianying_process", lambda _: True)
    monkeypatch.setattr(ui_automation, "_click_top_tab", lambda *_: None)
    monkeypatch.setattr(ui_automation.time, "sleep", lambda _: None)

    with pytest.raises(ui_automation.JianyingAutomationError, match="足够素材控件"):
        ui_automation.assemble_jianying_timeline(
            video_clip_count=2, audio_clip_count=2
        )
