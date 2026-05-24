"""生成一张带按钮的测试截图，用于验证 pipeline。"""
import os
from PIL import Image, ImageDraw, ImageFont

def create_login_screen(path: str):
    # 1080x1920 竖屏手游风格
    W, H = 1080, 1920
    img = Image.new("RGB", (W, H), "#2C3E50")
    draw = ImageDraw.Draw(img)

    # 标题
    font_paths = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "arial.ttf",
    ]
    font = None
    for fp in font_paths:
        try:
            font = ImageFont.truetype(fp, 40)
            break
        except:
            continue
    if font is None:
        font = ImageFont.load_default()

    font_title = font.font_variant(size=72)
    font_btn = font.font_variant(size=48)
    font_input = font.font_variant(size=36)

    draw.text((W//2, 300), "Legend of AI", fill="white", font=font_title, anchor="mm")

    # 账号输入框
    draw.rectangle([190, 600, 890, 700], fill="#ECF0F1", outline="#BDC3C7", width=4)
    draw.text((220, 650), "账号 / Account", fill="#7F8C8D", font=font_input, anchor="lm")

    # 密码输入框
    draw.rectangle([190, 740, 890, 840], fill="#ECF0F1", outline="#BDC3C7", width=4)
    draw.text((220, 790), "密码 / Password", fill="#7F8C8D", font=font_input, anchor="lm")

    # 登录按钮（蓝色）
    draw.rectangle([190, 920, 890, 1040], fill="#3498DB", outline="#2980B9", width=4)
    draw.text((W//2, 980), "登录 / Login", fill="white", font=font_btn, anchor="mm")

    # 注册按钮（绿色）
    draw.rectangle([190, 1080, 890, 1180], fill="#2ECC71", outline="#27AE60", width=4)
    draw.text((W//2, 1130), "注册账号 / Register", fill="white", font=font_btn, anchor="mm")

    # 关闭 X 按钮（右上角）
    draw.rectangle([940, 60, 1020, 140], fill="#E74C3C", outline="#C0392B", width=3)
    draw.text((980, 100), "X", fill="white", font=font_btn, anchor="mm")

    # 返回箭头（左上角）
    draw.rectangle([60, 60, 140, 140], fill="#34495E", outline="#2C3E50", width=3)
    draw.text((100, 100), "<", fill="white", font=font_btn, anchor="mm")

    # 菜单按钮
    draw.rectangle([60, 1160, 200, 1220], fill="#F39C12", outline="#D35400", width=3)
    draw.text((130, 1190), "菜单", fill="white", font=font_input, anchor="mm")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path)
    print(f"测试图已保存: {path}")


if __name__ == "__main__":
    create_login_screen("storage/samples/test_login.png")
