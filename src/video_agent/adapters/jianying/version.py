"""剪映版本检测与草稿路径解析。

提供 JianyingVersionInfo 数据类、detect_jianying_version 检测函数，
以及用于定位 Windows 原生草稿目录的 draft_project_path 工具函数。
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class JianyingVersionInfo:
    """剪映版本与草稿加密状态检测结果。

    属性:
        version: (major, minor, patch) 三元组，无法读取时为 None。
        encrypted_drafts: True 表示草稿已加密，不可直写；False 表示明文草稿。
        detection_method: 检测来源，"executable" | "draft_content" | "unknown"。
        executable_path: 检测到的可执行文件路径，未从可执行文件检测时为 None。
    """

    version: tuple[int, int, int] | None
    encrypted_drafts: bool
    detection_method: str  # "executable" | "draft_content" | "unknown"
    executable_path: Path | None

    @property
    def supports_direct_write(self) -> bool:
        """草稿未加密时返回 True，可使用 pyJianYingDraft 直写。

        返回:
            encrypted_drafts 为 False 时返回 True，否则返回 False。
        """
        return not self.encrypted_drafts


# 剪映开始对草稿加密的版本阈值（包含该版本）
_ENCRYPTION_THRESHOLD = (6, 0, 0)


def draft_project_path(project_name: str) -> Path:
    """解析 Windows 剪映原生草稿目录下的目标草稿路径。

    参数:
        project_name: 目标草稿名称，不得包含路径分隔符（不能跨目录）。

    返回:
        Windows 剪映标准草稿根目录下的目标草稿路径。

    异常:
        RuntimeError: 草稿名称含路径分隔符，或无法获取 LOCALAPPDATA 环境变量时抛出。
    """
    # 防止路径穿越：拒绝空字符串、"."、".." 以及含路径分隔符的名称
    if not project_name or project_name in {".", ".."} or Path(project_name).name != project_name:
        raise RuntimeError("目标草稿名称不能为空或包含路径字符")
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise RuntimeError("无法获得 LOCALAPPDATA，不能定位剪映原生草稿")
    return (
        Path(local)
        / "JianyingPro"
        / "User Data"
        / "Projects"
        / "com.lveditor.draft"
        / project_name
    )


def _default_executable_path() -> Path:
    """返回剪映可执行文件的默认 Windows 路径。

    返回:
        LOCALAPPDATA 下剪映可执行文件的标准路径。
    """
    return Path(os.environ.get("LOCALAPPDATA", "")) / "JianyingPro" / "JianyingPro.exe"


def _default_draft_root() -> Path:
    """返回剪映草稿根目录的默认 Windows 路径。

    返回:
        LOCALAPPDATA 下剪映草稿根目录的标准路径。
    """
    return (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "JianyingPro"
        / "User Data"
        / "Projects"
        / "com.lveditor.draft"
    )


def _read_exe_version(path: Path) -> tuple[int, int, int] | None:
    """通过 ctypes 读取 Windows PE 文件的版本号。

    仅在 win32 平台有效；非 Windows 或读取出错时安全返回 None。

    参数:
        path: 可执行文件路径。

    返回:
        (major, minor, patch) 三元组；读取失败时返回 None。
    """
    try:
        import ctypes

        str_path = str(path)
        # 查询版本资源缓冲区大小
        size = ctypes.windll.version.GetFileVersionInfoSizeW(str_path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(str_path, None, size, buf):
            return None
        p_fixed = ctypes.c_void_p()
        n_fixed = ctypes.c_uint()
        # 读取固定版本信息块
        if not ctypes.windll.version.VerQueryValueW(
            buf, "\\", ctypes.byref(p_fixed), ctypes.byref(n_fixed)
        ):
            return None

        class _VS_FIXEDFILEINFO(ctypes.Structure):
            """VS_FIXEDFILEINFO 结构体，映射 PE 版本资源的固定字段。"""

            _fields_ = [
                ("dwSignature", ctypes.c_uint32),
                ("dwStrucVersion", ctypes.c_uint32),
                ("dwFileVersionMS", ctypes.c_uint32),  # 高16位=major, 低16位=minor
                ("dwFileVersionLS", ctypes.c_uint32),  # 高16位=patch, 低16位=build
                ("dwProductVersionMS", ctypes.c_uint32),
                ("dwProductVersionLS", ctypes.c_uint32),
                ("dwFileFlagsMask", ctypes.c_uint32),
                ("dwFileFlags", ctypes.c_uint32),
                ("dwFileOS", ctypes.c_uint32),
                ("dwFileType", ctypes.c_uint32),
                ("dwFileSubtype", ctypes.c_uint32),
                ("dwFileDateMS", ctypes.c_uint32),
                ("dwFileDateLS", ctypes.c_uint32),
            ]

        info = ctypes.cast(p_fixed, ctypes.POINTER(_VS_FIXEDFILEINFO)).contents
        major = info.dwFileVersionMS >> 16
        minor = info.dwFileVersionMS & 0xFFFF
        patch = info.dwFileVersionLS >> 16
        return (major, minor, patch)
    except Exception:
        # 任何异常（ctypes 不可用、文件格式异常等）均安全返回 None
        return None


def _check_draft_encrypted(draft_root: Path) -> bool | None:
    """扫描草稿根目录下任意 draft_content.json，检查首字节是否为 '{'。

    首字节为 '{' 表示明文 JSON；其他内容（如 0x00）表示已加密的二进制格式。

    参数:
        draft_root: 剪映草稿根目录。

    返回:
        True 表示加密（首字节非 {），False 表示明文（首字节为 {），
        None 表示目录下无可用草稿文件。
    """
    try:
        for json_file in draft_root.glob("*/draft_content.json"):
            if json_file.is_file():
                first = json_file.read_bytes()[:1]
                if first:
                    # '{' 开头为合法 JSON，其他首字节视为加密
                    return first != b"{"
        return None
    except Exception:
        return None


def detect_jianying_version(
    *,
    executable_path: Path | None = None,
    draft_root: Path | None = None,
) -> JianyingVersionInfo:
    """检测本机剪映版本和草稿加密状态。所有异常内部捕获，从不向外抛出。

    检测优先级：
    1. 非 Windows 平台 → 直接返回 unknown（默认加密）。
    2. 读取可执行文件版本号 → 与加密阈值比较。
    3. 扫描草稿目录首字节 → 推断是否加密。
    4. 均失败 → 返回 unknown（默认加密，保守安全）。

    参数:
        executable_path: 注入测试用的剪映可执行文件路径；None 时使用真实默认路径。
        draft_root: 注入测试用的草稿根目录；None 时使用真实默认目录。

    返回:
        包含版本号、加密状态和检测方法的 JianyingVersionInfo。
    """
    # 非 Windows 平台无剪映，保守返回加密状态
    if sys.platform != "win32":
        return JianyingVersionInfo(
            version=None,
            encrypted_drafts=True,
            detection_method="unknown",
            executable_path=None,
        )

    exe = executable_path if executable_path is not None else _default_executable_path()
    root = draft_root if draft_root is not None else _default_draft_root()

    try:
        # 优先通过可执行文件版本号判断
        if exe.is_file():
            ver = _read_exe_version(exe)
            if ver is not None:
                return JianyingVersionInfo(
                    version=ver,
                    encrypted_drafts=ver >= _ENCRYPTION_THRESHOLD,
                    detection_method="executable",
                    executable_path=exe,
                )

        # 退而通过草稿内容首字节判断
        encrypted = _check_draft_encrypted(root)
        if encrypted is not None:
            return JianyingVersionInfo(
                version=None,
                encrypted_drafts=encrypted,
                detection_method="draft_content",
                executable_path=None,
            )
    except Exception:
        # 任何 OSError 或其他异常均保守返回加密状态
        pass

    # 两种方法均失败，保守返回加密状态
    return JianyingVersionInfo(
        version=None,
        encrypted_drafts=True,
        detection_method="unknown",
        executable_path=None,
    )
