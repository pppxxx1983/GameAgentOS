"""
Game Interface Definitions

游戏界面定义模块，负责：
- 游戏整体配置 (GameProfile)
- 各界面 (Screen) 的定义
- UI 元素 (Element) 的模板和位置配置
- 界面转移规则

该模块只包含纯数据和配置，不包含识别算法。
识别算法在 vision/ 目录下。
"""

from .profile import GAME_PROFILE, load_profile

__all__ = [
    "GAME_PROFILE",
    "load_profile",
]
