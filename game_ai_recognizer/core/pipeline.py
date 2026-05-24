import os
import logging
from typing import Dict, List
from PIL import Image, ImageDraw

from detectors.ocr_detector import OCRDetector
from detectors.ui_detector import UIDetector
from detectors.vlm_detector import VLMDetector
from detectors.merge_detector import MergeDetector
from rules.scene_rules import detect_scene

logger = logging.getLogger(__name__)


class AnalyzePipeline:
    def __init__(self):
        self.ocr_detector = OCRDetector()
        self.ui_detector = UIDetector()
        self.vlm_detector = VLMDetector()
        self.merge_detector = MergeDetector()

    def run(self, image_path: str) -> Dict:
        logger.info("Analyzing image: %s", image_path)

        # 1. OCR 找文字 + 规则过滤
        ocr_regions = self.ocr_detector.detect(image_path)
        logger.info("OCR found %d clickable regions", len(ocr_regions))

        # 2. CV 兜底检测无文字 UI
        ui_regions = self.ui_detector.detect(image_path)
        logger.info("UI detector found %d regions", len(ui_regions))

        # 3. VLM 大模型兜底（需配置 API Key）
        vlm_regions = self.vlm_detector.detect(image_path)
        logger.info("VLM found %d regions", len(vlm_regions))

        # 4. 合并去重
        clickables = self.merge_detector.merge(ocr_regions, ui_regions, vlm_regions)
        logger.info("After merge: %d regions", len(clickables))

        # 5. 补齐 center 字段
        for c in clickables:
            if "center" not in c or not c["center"]:
                x, y, w, h = c["bbox"]
                c["center"] = [x + w // 2, y + h // 2]

        # 6. 场景判断
        scene, state = detect_scene(clickables)

        # 7. 生成画框调试图
        debug_image = self._draw_debug(image_path, clickables)

        return {
            "scene": scene,
            "state": state,
            "clickables": clickables,
            "debug_image": debug_image,
        }

    def _draw_debug(self, image_path: str, clickables: List[Dict]) -> str:
        image = Image.open(image_path).convert("RGB")
        draw = ImageDraw.Draw(image)

        # 尝试加载中文字体
        font = None
        for fp in ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]:
            try:
                from PIL import ImageFont
                font = ImageFont.truetype(fp, 20)
                break
            except:
                continue

        color_map = {
            "button": "#00FF00",
            "input":  "#0088FF",
            "icon":   "#FF00FF",
            "close":  "#FF0000",
            "back":   "#FFAA00",
            "menu":   "#00FFFF",
            "default": "#FFFFFF",
        }

        for c in clickables:
            x, y, w, h = c["bbox"]
            color = color_map.get(c.get("type", "button"), color_map["default"])

            # 外框
            draw.rectangle([x, y, x + w, y + h], outline=color, width=3)
            # 中心点
            cx, cy = c.get("center", [x + w // 2, y + h // 2])
            r = 4
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
            # 标签
            label = f"{c['id']}: {c.get('name', '')} [{c.get('confidence', 0):.2f}]"
            try:
                draw.text((x, max(y - 22, 0)), label, fill=color, font=font)
            except:
                draw.text((x, max(y - 14, 0)), label, fill=color)

        base_name = os.path.splitext(os.path.basename(image_path))[0]
        debug_dir = os.path.join("storage", "debug")
        os.makedirs(debug_dir, exist_ok=True)
        debug_path = os.path.join(debug_dir, f"{base_name}_boxed.png")
        image.save(debug_path)
        return debug_path
