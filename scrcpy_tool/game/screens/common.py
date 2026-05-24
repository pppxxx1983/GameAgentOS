"""
Common Screen Definitions

界面的基础类和共享定义。
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ScreenState:
    """界面内的具体状态。"""
    name: str
    description: str
    # 该状态下特有的元素要求
    required_elements: List[str] = field(default_factory=list)
    # 该状态下需要避开的动态区域
    avoid_regions: List[List[float]] = field(default_factory=list)


@dataclass
class ScreenBase:
    """界面基类定义。"""
    name: str
    description: str
    family: str  # 所属大类别: lobby, battle, menu, popup, loading, login
    required_elements: List[str] = field(default_factory=list)
    min_match: int = 1
    states: List[ScreenState] = field(default_factory=list)
    # 该界面下可能出现的弹窗（不改变 family）
    possible_popups: List[str] = field(default_factory=list)
    # 界面截图保存路径（用于快速模板提取）
    sample_path: Optional[str] = None


# 预定义的界面家族
FAMILY_LOGIN = "login"
FAMILY_LOBBY = "lobby"
FAMILY_BATTLE = "battle"
FAMILY_MENU = "menu"
FAMILY_POPUP = "popup"
FAMILY_LOADING = "loading"
FAMILY_UNKNOWN = "unknown"

FAMILIES = [
    FAMILY_LOGIN,
    FAMILY_LOBBY,
    FAMILY_BATTLE,
    FAMILY_MENU,
    FAMILY_POPUP,
    FAMILY_LOADING,
    FAMILY_UNKNOWN,
]
