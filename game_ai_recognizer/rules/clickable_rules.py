import re
from typing import Dict, List, Tuple

# ========== 关键词库 ==========

BUTTON_KEYWORDS = [
    # 中文
    "登录", "登入", "注册", "注册账号", "开始", "确认", "确定", "取消", "返回", "退出",
    "进入", "挑战", "战斗", "领取", "奖励", "商店", "设置", "帮助", "公告",
    "任务", "背包", "邮件", "好友", "排行", "活动", "抽卡", "召唤", "强化",
    "升级", "合成", "分解", "出售", "购买", "充值", "兑换", "分享", "跳过",
    "继续", "重试", "重新开始", "下一关", "上一关", "主页", "首页",
    # 英文
    "login", "log in", "sign in", "register", "start", "begin", "play",
    "confirm", "ok", "cancel", "back", "exit", "quit", "close", "next",
    "skip", "continue", "retry", "settings", "shop", "reward", "claim",
    "challenge", "battle", "fight", "merge", "upgrade", "buy", "sell",
]

CLOSE_PATTERNS = [
    r"^[×xXＸ]+$",
    r"^关闭$",
    r"^close$",
    r"^退出$",
    r"^exit$",
]

BACK_PATTERNS = [
    r"^返回$",
    r"^back$",
    r"^←$",
    r"^<$",
]

MENU_PATTERNS = [
    r"^菜单$",
    r"^menu$",
    r"^≡$",
    r"^☰$",
]

INPUT_HINTS = [
    "请输入", "账号", "密码", "用户名", "手机号", "验证码", "搜索", "昵称",
    "search", "input", "email", "account", "password", "id",
]

ACTION_WORDS = ["去", "点", "按", "选", "切", "换", "开", "关", "进", "出"]


def is_clickable_by_text(text: str) -> Tuple[bool, str, str]:
    """
    根据文字内容判断是否是可点击元素。
    返回: (是否可点击, 元素类型, 原因)
    """
    t = text.strip()
    t_lower = t.lower()
    if not t:
        return False, "", ""

    # 关闭按钮
    for pat in CLOSE_PATTERNS:
        if re.search(pat, t):
            return True, "close", f"识别到关闭标识: {text}"

    # 返回按钮
    for pat in BACK_PATTERNS:
        if re.search(pat, t):
            return True, "back", f"识别到返回标识: {text}"

    # 菜单按钮
    for pat in MENU_PATTERNS:
        if re.search(pat, t):
            return True, "menu", f"识别到菜单标识: {text}"

    # 通用按钮关键词（精确或包含匹配）
    for kw in BUTTON_KEYWORDS:
        kw_lower = kw.lower()
        if t_lower == kw_lower or t_lower.startswith(kw_lower + " ") or t_lower.endswith(" " + kw_lower):
            return True, "button", f"匹配按钮关键词 '{kw}': {text}"
        if kw_lower in t_lower and len(kw) >= 2:
            return True, "button", f"包含按钮关键词 '{kw}': {text}"

    # 短文本（1-4字）含动作词
    if len(t) <= 4:
        if any(w in t for w in ACTION_WORDS):
            return True, "button", f"短文本含动作词: {text}"

    # 输入框提示（放最后，避免覆盖按钮关键词）
    for hint in INPUT_HINTS:
        if hint.lower() in t_lower:
            return True, "input", f"识别到输入框提示: {text}"

    return False, "", ""


def enrich_ocr_with_rules(ocr_results: List[Dict]) -> List[Dict]:
    """OCR 原始结果 → 规则过滤 → 只保留可点击的"""
    clickables = []
    for i, det in enumerate(ocr_results):
        text = det.get("text", "")
        is_click, elem_type, reason = is_clickable_by_text(text)
        if is_click:
            clickables.append({
                "id": f"ocr_{i:03d}",
                "name": text if text else f"{elem_type}_{i}",
                "type": elem_type,
                "bbox": det["bbox"],
                "text": text,
                "confidence": det.get("confidence", 0.8),
                "source": ["ocr", "rule"],
                "reason": reason,
            })
    return clickables
