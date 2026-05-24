"""
Application settings management.

Settings are persisted to <project>/config/settings.json.
The project path is managed by config.project.ProjectPaths.
"""
import json
import os
from dataclasses import dataclass, asdict, fields
from pathlib import Path
from typing import Optional

from config.project import ProjectPaths


@dataclass
class AppSettings:
    """All user-configurable settings."""

    # ADB & scrcpy
    adb_path: str = "adb"
    scrcpy_bitrate: int = 8_000_000
    scrcpy_max_fps: int = 60
    scrcpy_max_width: int = 0          # 0 = no limit

    # Recording
    output_dir: str = "recordings"     # 相对于工程根目录，或绝对路径
    record_fps: float = 30.0

    # UI
    auto_connect: bool = False
    touch_display_duration: float = 0.5

    # Game profile
    active_game_profile: str = "default"

    @property
    def _config_path(self) -> Path:
        """返回当前工程的配置文件路径。"""
        return ProjectPaths.settings_file()

    @classmethod
    def load(cls) -> "AppSettings":
        """从当前工程加载设置，如果不存在则返回默认值。"""
        ProjectPaths.ensure_all_dirs()

        path = ProjectPaths.settings_file()
        if path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Only accept known fields
                valid = {f.name for f in fields(cls)}
                filtered = {k: v for k, v in data.items() if k in valid}
                return cls(**filtered)
            except Exception:
                pass
        return cls()

    def save(self):
        """保存到当前工程。"""
        ProjectPaths.ensure_all_dirs()
        payload = asdict(self)
        with open(self._config_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def get_output_dir(self) -> str:
        """
        返回录制输出目录的绝对路径。
        如果 output_dir 是相对路径，则基于当前工程根目录解析。
        """
        path = Path(self.output_dir)
        if not path.is_absolute():
            path = ProjectPaths.root() / path
        return str(path.resolve())

    def get_size_str(self) -> Optional[str]:
        """Return scrcpy size string like '720x1280' or None."""
        if self.scrcpy_max_width > 0:
            return None
        return None
