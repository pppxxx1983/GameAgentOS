"""
Game Profile

游戏整体配置定义。
包含：
- 游戏基本信息
- UI 元素定义（位置、模板、阈值）
- 界面（Screen）定义
- 界面转移规则

使用方式：
    from game.profile import GAME_PROFILE, get_templates_dir
    elements = GAME_PROFILE["elements"]
    screens = GAME_PROFILE["screens"]
"""

from pathlib import Path
from typing import Any, Dict

from config.project import ProjectPaths


# 游戏设计分辨率，所有 rect 基于此分辨率定义
# 检测时会自动缩放适配
DESIGN_RESOLUTION = (1080, 2400)

# UI 元素定义
# rect: [x1_ratio, y1_ratio, x2_ratio, y2_ratio]，基于设计分辨率
ELEMENTS = {
    # ===== 通用元素（多个界面共享）=====
    "avatar_icon": {
        "rect": [0.84, 0.00, 1.00, 0.18],
        "template": "avatar_icon.png",
        "threshold": 0.85,
        "description": "右上角玩家头像",
    },
    "chat_panel": {
        "rect": [0.00, 0.70, 0.35, 1.00],
        "template": "chat_panel.png",
        "threshold": 0.80,
        "description": "左下角聊天面板",
    },
    "action_buttons": {
        "rect": [0.78, 0.65, 1.00, 1.00],
        "template": "action_buttons.png",
        "threshold": 0.80,
        "description": "右下角操作按钮区",
    },
    "close_button": {
        "rect": [0.90, 0.02, 0.98, 0.10],
        "template": "close_button.png",
        "threshold": 0.85,
        "description": "通用关闭按钮（右上角）",
    },
    "back_button": {
        "rect": [0.02, 0.02, 0.12, 0.10],
        "template": "back_button.png",
        "threshold": 0.85,
        "description": "通用返回按钮（左上角）",
    },

    # ===== 战斗相关元素 =====
    "hp_bar_self": {
        "rect": [0.02, 0.02, 0.30, 0.08],
        "template": "hp_bar_self.png",
        "threshold": 0.80,
        "description": "自己血条",
    },
    "skill_buttons": {
        "rect": [0.65, 0.75, 0.98, 0.98],
        "template": "skill_buttons.png",
        "threshold": 0.80,
        "description": "技能按钮区域",
    },
    "enemy_hp": {
        "rect": [0.30, 0.02, 0.70, 0.08],
        "template": "enemy_hp.png",
        "threshold": 0.75,
        "description": "敌人/Boss 血条",
    },
    "auto_battle_button": {
        "rect": [0.85, 0.15, 0.98, 0.25],
        "template": "auto_battle.png",
        "threshold": 0.80,
        "description": "自动战斗按钮",
    },

    # ===== 菜单相关元素 =====
    "menu_grid": {
        "rect": [0.05, 0.15, 0.95, 0.85],
        "template": "menu_grid.png",
        "threshold": 0.75,
        "description": "菜单网格布局",
    },
    "tab_buttons": {
        "rect": [0.10, 0.10, 0.90, 0.18],
        "template": "tab_buttons.png",
        "threshold": 0.75,
        "description": "顶部 Tab 按钮",
    },

    # ===== 弹窗相关元素 =====
    "popup_mask": {
        "rect": [0.00, 0.00, 1.00, 1.00],
        "template": "popup_mask.png",
        "threshold": 0.70,
        "description": "弹窗遮罩层（半透明黑色）",
    },
    "confirm_button": {
        "rect": [0.35, 0.75, 0.65, 0.85],
        "template": "confirm_button.png",
        "threshold": 0.80,
        "description": "确认/确定按钮",
    },
    "cancel_button": {
        "rect": [0.15, 0.75, 0.45, 0.85],
        "template": "cancel_button.png",
        "threshold": 0.80,
        "description": "取消按钮",
    },

    # ===== Loading 相关 =====
    "loading_spinner": {
        "rect": [0.40, 0.40, 0.60, 0.60],
        "template": "loading_spinner.png",
        "threshold": 0.70,
        "description": "Loading 转圈图标",
    },
    "loading_text": {
        "rect": [0.30, 0.60, 0.70, 0.70],
        "template": "loading_text.png",
        "threshold": 0.75,
        "description": "Loading 文字提示",
    },

    # ===== 登录/选区相关 =====
    "login_input": {
        "rect": [0.20, 0.35, 0.80, 0.50],
        "template": "login_input.png",
        "threshold": 0.80,
        "description": "登录输入框区域",
    },
    "login_button": {
        "rect": [0.30, 0.55, 0.70, 0.65],
        "template": "login_button.png",
        "threshold": 0.85,
        "description": "登录按钮",
    },
    "server_list": {
        "rect": [0.10, 0.20, 0.90, 0.80],
        "template": "server_list.png",
        "threshold": 0.75,
        "description": "服务器列表",
    },
}

# 界面（Screen）定义
SCREENS = {
    # ===== 进入游戏前 =====
    "login": {
        "required": ["login_input", "login_button"],
        "min_match": 2,
        "description": "登录界面",
    },
    "server_select": {
        "required": ["server_list"],
        "min_match": 1,
        "description": "选区/选服界面",
    },
    "loading_update": {
        "required": ["loading_spinner", "loading_text"],
        "min_match": 1,
        "description": "资源更新/加载中",
    },

    # ===== 游戏主界面 =====
    "main_city": {
        "required": ["avatar_icon", "chat_panel", "action_buttons"],
        "min_match": 2,
        "description": "主城/自由地图",
    },

    # ===== 战斗 =====
    "battle": {
        "required": ["hp_bar_self", "skill_buttons"],
        "min_match": 2,
        "description": "战斗中",
    },
    "battle_result": {
        "required": ["confirm_button", "close_button"],
        "min_match": 1,
        "description": "战斗结算界面",
    },

    # ===== 菜单 =====
    "menu_backpack": {
        "required": ["menu_grid", "close_button", "tab_buttons"],
        "min_match": 2,
        "description": "背包/菜单界面",
    },
    "menu_settings": {
        "required": ["tab_buttons", "close_button"],
        "min_match": 2,
        "description": "设置界面",
    },

    # ===== 弹窗 =====
    "popup_notice": {
        "required": ["popup_mask", "confirm_button"],
        "min_match": 2,
        "description": "公告/提示弹窗",
    },
    "popup_revive": {
        "required": ["popup_mask", "confirm_button", "cancel_button"],
        "min_match": 2,
        "description": "复活确认弹窗",
    },
}

# 界面转移规则（合法的转移路径）
TRANSITIONS = {
    # 进入游戏前
    "login": ["server_select", "loading_update", "popup_notice"],
    "server_select": ["loading_update", "login", "popup_notice"],
    "loading_update": ["main_city", "battle", "login"],

    # 主城
    "main_city": ["battle", "menu_backpack", "menu_settings", "popup_notice", "loading_update"],

    # 战斗
    "battle": ["battle_result", "popup_revive", "main_city"],
    "battle_result": ["main_city", "battle", "popup_notice"],
    "popup_revive": ["battle", "main_city"],

    # 菜单
    "menu_backpack": ["main_city", "popup_notice"],
    "menu_settings": ["main_city"],

    # 弹窗
    "popup_notice": ["main_city", "battle", "battle_result", "login", "server_select", "menu_backpack"],

    # 未知状态可以转到任何状态
    "unknown": list(SCREENS.keys()),
}

# 聚合为统一的游戏配置
GAME_PROFILE = {
    "game_name": "YourGameName",
    "design_resolution": DESIGN_RESOLUTION,
    "elements": ELEMENTS,
    "screens": SCREENS,
    "transitions": TRANSITIONS,
}


def load_profile() -> Dict[str, Any]:
    """加载游戏配置。"""
    return GAME_PROFILE.copy()


def get_templates_dir() -> Path:
    """获取模板图片目录路径。"""
    return ProjectPaths.game_templates_dir()
