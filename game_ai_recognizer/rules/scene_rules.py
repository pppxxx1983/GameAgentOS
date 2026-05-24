from typing import List, Dict


def detect_scene(clickables: List[Dict]) -> tuple[str, str]:
    """
    根据检测到的可点击元素，简单推断当前场景和状态。
    返回: (scene, state)
    """
    texts = " ".join([c.get("text", "").lower() for c in clickables])
    types = [c.get("type", "") for c in clickables]

    # 登录场景
    login_kw = ["登录", "login", "账号", "密码", "注册", "register", "手机号"]
    if any(k in texts for k in login_kw):
        if "input" in types:
            return "login", "login_form"
        return "login", "login_entry"

    # 主菜单 / 大厅
    menu_kw = ["开始", "play", "start", "菜单", "menu", "设置", "settings", "商店", "shop"]
    if any(k in texts for k in menu_kw):
        if "menu" in types or len([t for t in types if t == "button"]) >= 3:
            return "main", "main_menu"
        return "main", "main_entry"

    # 战斗 / 游戏内
    battle_kw = ["战斗", "挑战", "attack", "skill", "技能", "道具", "暂停", "auto"]
    if any(k in texts for k in battle_kw):
        return "battle", "battle_active"

    # 弹窗 / 对话框（元素少 + 有关闭按钮）
    close_count = types.count("close")
    if close_count > 0 and len(clickables) <= 4:
        return "popup", "dialog"

    # 无元素
    if len(clickables) == 0:
        return "unknown", "empty"

    return "unknown", "active"
