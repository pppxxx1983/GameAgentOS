"""
Project Paths Manager

统一管理工程目录下的所有路径。
工程路径可由用户指定（打开/创建工程），不固定在代码目录。

使用方式:
    from config.project import ProjectPaths, ProjectManager

    # 打开已有工程
    ProjectPaths.set_root("D:/MyGameProjects/ProjectA")

    # 或创建新工程
    ProjectManager.create_project("D:/MyGameProjects/ProjectB", game_name="某游戏")

    # 然后获取各类目录
    ProjectPaths.settings_file()      # <project>/config/settings.json
    ProjectPaths.recordings_dir()     # <project>/recordings/
    ProjectPaths.data_dir()           # <project>/data/
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional


PROJECT_FILE = "project.json"


class ProjectPaths:
    """工程路径管理器。所有路径基于当前设置的工程根目录。"""

    _root: Optional[Path] = None

    @classmethod
    def root(cls) -> Path:
        """返回当前工程根目录。"""
        if cls._root is None:
            # 默认使用代码所在目录（向后兼容）
            cls._root = Path(__file__).parent.parent.resolve()
        return cls._root

    @classmethod
    def set_root(cls, path: str | Path):
        """设置工程根目录（打开工程时调用）。"""
        cls._root = Path(path).resolve()

    @classmethod
    def is_valid_project(cls, path: str | Path) -> bool:
        """检查目录是否是一个合法的工程（包含 project.json）。"""
        return (Path(path) / PROJECT_FILE).exists()

    # ===== 一级目录 =====

    @classmethod
    def config_dir(cls) -> Path:
        """配置目录: <root>/config/"""
        return cls.root() / "config"

    @classmethod
    def recordings_dir(cls) -> Path:
        """录制文件目录: <root>/recordings/"""
        return cls.root() / "recordings"

    @classmethod
    def data_dir(cls) -> Path:
        """数据目录: <root>/data/"""
        return cls.root() / "data"

    @classmethod
    def game_dir(cls) -> Path:
        """游戏定义目录: <root>/game/"""
        return cls.root() / "game"

    # ===== 配置子目录 =====

    @classmethod
    def game_config_dir(cls) -> Path:
        """游戏配置目录: <root>/config/game/"""
        return cls.config_dir() / "game"

    # ===== 数据子目录 =====

    @classmethod
    def cache_dir(cls) -> Path:
        """缓存目录: <root>/data/cache/"""
        return cls.data_dir() / "cache"

    @classmethod
    def logs_dir(cls) -> Path:
        """日志目录: <root>/data/logs/"""
        return cls.data_dir() / "logs"

    @classmethod
    def recognition_dir(cls) -> Path:
        """识别结果目录: <root>/data/recognition/"""
        return cls.data_dir() / "recognition"

    @classmethod
    def decisions_dir(cls) -> Path:
        """识别决策日志目录: <root>/data/decisions/"""
        return cls.data_dir() / "decisions"

    @classmethod
    def scenes_dir(cls) -> Path:
        """场景 profile 目录: <root>/data/scenes/"""
        return cls.data_dir() / "scenes"

    @classmethod
    def review_packets_dir(cls) -> Path:
        """稳定段审核数据包目录: <root>/data/review_packets/"""
        return cls.data_dir() / "review_packets"

    @classmethod
    def cache_frames_dir(cls) -> Path:
        """临时帧缓存目录: <root>/data/cache/frames/"""
        return cls.cache_dir() / "frames"

    # ===== 具体文件路径 =====

    @classmethod
    def project_file(cls) -> Path:
        """工程标识文件: <root>/project.json"""
        return cls.root() / PROJECT_FILE

    @classmethod
    def settings_file(cls) -> Path:
        """应用设置文件: <root>/config/settings.json"""
        return cls.config_dir() / "settings.json"

    @classmethod
    def game_profile_file(cls, name: str = "default") -> Path:
        """游戏配置文件: <root>/config/game/{name}.json"""
        return cls.game_config_dir() / f"{name}.json"

    @classmethod
    def game_templates_dir(cls) -> Path:
        """游戏模板目录: <root>/game/templates/"""
        return cls.game_dir() / "templates"

    @classmethod
    def game_profiles_dir(cls) -> Path:
        """游戏 profile 备份目录: <root>/game/profiles/"""
        return cls.game_dir() / "profiles"

    # ===== 工具方法 =====

    @classmethod
    def ensure_all_dirs(cls):
        """确保所有目录都存在，不存在则创建。"""
        dirs = [
            cls.config_dir(),
            cls.game_config_dir(),
            cls.recordings_dir(),
            cls.data_dir(),
            cls.cache_dir(),
            cls.cache_frames_dir(),
            cls.logs_dir(),
            cls.recognition_dir(),
            cls.decisions_dir(),
            cls.scenes_dir(),
            cls.review_packets_dir(),
            cls.game_templates_dir(),
            cls.game_profiles_dir(),
        ]
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)

    @classmethod
    def relative_to_root(cls, path: str | Path) -> Path:
        """将任意路径转为相对于工程根目录的路径。"""
        return Path(path).resolve().relative_to(cls.root())


class ProjectManager:
    """
    工程管理器。

    负责创建、打开、管理工程。
    工程是一个独立文件夹，包含所有配置、录制、模板、识别结果。
    """

    @classmethod
    def create_project(cls, path: str | Path, game_name: str = "UnknownGame", **kwargs) -> Path:
        """
        创建新工程。

        Args:
            path: 工程目录路径
            game_name: 游戏名称
            **kwargs: 其他工程元数据

        Returns:
            工程根目录 Path
        """
        root = Path(path).resolve()
        if root.exists() and any(root.iterdir()):
            raise FileExistsError(f"目录已存在且非空: {root}")

        # 设置当前工程路径
        ProjectPaths.set_root(root)

        # 创建目录结构
        ProjectPaths.ensure_all_dirs()

        # 写入 project.json
        project_info = {
            "name": root.name,
            "game_name": game_name,
            "created_at": datetime.now().isoformat(),
            "version": "1.0.0",
            **kwargs,
        }
        with open(ProjectPaths.project_file(), "w", encoding="utf-8") as f:
            json.dump(project_info, f, ensure_ascii=False, indent=2)

        # 写入默认 settings.json
        from core.settings import AppSettings
        settings = AppSettings()
        settings.save()

        # 写入默认 game profile
        cls._init_default_game_profile(game_name)

        print(f"工程创建成功: {root}")
        return root

    @classmethod
    def open_project(cls, path: str | Path) -> Dict[str, Any]:
        """
        打开已有工程。

        Args:
            path: 工程目录路径

        Returns:
            project.json 内容
        """
        root = Path(path).resolve()
        if not root.exists():
            raise FileNotFoundError(f"工程目录不存在: {root}")

        if not ProjectPaths.is_valid_project(root):
            raise ValueError(f"不是合法的工程目录（缺少 {PROJECT_FILE}）: {root}")

        ProjectPaths.set_root(root)

        with open(ProjectPaths.project_file(), "r", encoding="utf-8") as f:
            info = json.load(f)

        # 确保目录结构完整（兼容旧工程）
        ProjectPaths.ensure_all_dirs()

        print(f"工程打开成功: {root} ({info.get('game_name', 'Unknown')})")
        return info

    @classmethod
    def get_project_info(cls) -> Optional[Dict[str, Any]]:
        """获取当前工程信息。"""
        if not ProjectPaths.project_file().exists():
            return None
        with open(ProjectPaths.project_file(), "r", encoding="utf-8") as f:
            return json.load(f)

    @classmethod
    def update_project_info(cls, **kwargs):
        """更新当前工程信息。"""
        info = cls.get_project_info() or {}
        info.update(kwargs)
        with open(ProjectPaths.project_file(), "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)

    @classmethod
    def list_recent_projects(cls, history_file: Optional[Path] = None) -> list:
        """
        获取最近打开的工程列表。
        历史记录保存在代码目录下的 .projects_history.json 中。
        """
        if history_file is None:
            history_file = Path(__file__).parent.parent / ".projects_history.json"

        if not history_file.exists():
            return []

        with open(history_file, "r", encoding="utf-8") as f:
            return json.load(f)

    @classmethod
    def add_to_recent(cls, path: str | Path, history_file: Optional[Path] = None):
        """添加工程到最近列表。"""
        if history_file is None:
            history_file = Path(__file__).parent.parent / ".projects_history.json"

        recent = cls.list_recent_projects(history_file)
        path_str = str(Path(path).resolve())

        # 去重并移到最前
        recent = [p for p in recent if p != path_str]
        recent.insert(0, path_str)
        recent = recent[:10]  # 最多保留 10 个

        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(recent, f, ensure_ascii=False, indent=2)

    @staticmethod
    def _init_default_game_profile(game_name: str):
        """初始化默认游戏配置文件。"""
        from game.profile import GAME_PROFILE
        profile = GAME_PROFILE.copy()
        profile["game_name"] = game_name

        profile_path = ProjectPaths.game_profile_file("default")
        with open(profile_path, "w", encoding="utf-8") as f:
            json.dump(profile, f, ensure_ascii=False, indent=2)
