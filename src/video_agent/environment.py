from __future__ import annotations

import platform
import subprocess
import sys
from video_agent.runtime import resolve_executable
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class DependencyStatus:
    """记录单个外部依赖的检测结果。"""

    name: str
    available: bool
    path: str | None
    version: str | None


@dataclass(frozen=True)
class EnvironmentReport:
    """记录 Video Agent 运行环境检测结果。"""

    operating_system: str
    python_version: str
    dependencies: list[DependencyStatus]

    @property
    def ready(self) -> bool:
        """判断全部必需外部依赖是否可用。

        返回:
            全部依赖可用时返回 True，否则返回 False。
        """
        return all(dependency.available for dependency in self.dependencies)

    def as_dict(self) -> dict[str, object]:
        """将环境报告转换为可序列化字典。

        返回:
            包含系统、Python 和依赖状态的字典。
        """
        return {
            "operating_system": self.operating_system,
            "python_version": self.python_version,
            "ready": self.ready,
            "dependencies": [asdict(item) for item in self.dependencies],
        }


def _dependency_status(name: str) -> DependencyStatus:
    """检测指定命令是否可用并读取版本。

    参数:
        name: 需要检测的命令名称。

    返回:
        指定命令的检测结果。
    """
    path = resolve_executable(name)
    if path is None:
        return DependencyStatus(name=name, available=False, path=None, version=None)

    completed = subprocess.run(
        [path, "-version"],
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    first_line = (completed.stdout or completed.stderr).splitlines()
    version = first_line[0] if first_line else None
    return DependencyStatus(name=name, available=completed.returncode == 0, path=path, version=version)


def inspect_environment() -> EnvironmentReport:
    """检测 Video Agent 所需的本地运行环境。

    返回:
        当前系统、Python 和必需外部依赖的检测报告。
    """
    return EnvironmentReport(
        operating_system=platform.platform(),
        python_version=sys.version.split()[0],
        dependencies=[_dependency_status("ffmpeg"), _dependency_status("ffprobe")],
    )
