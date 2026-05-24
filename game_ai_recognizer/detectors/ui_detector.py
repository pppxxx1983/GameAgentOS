import cv2
import numpy as np
from PIL import Image
from typing import List, Dict
import logging

logger = logging.getLogger(__name__)


class UIDetector:
    """
    传统 CV 方法检测矩形 UI 元素（按钮、输入框等）。
    作为 OCR 和 VLM 的补充，专门找**没有文字**的纯色块/图标。
    """

    def __init__(self):
        pass

    def detect(self, image_path: str) -> List[Dict]:
        try:
            image = cv2.imread(image_path)
            if image is None:
                return []

            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            h_img, w_img = image.shape[:2]

            # 自适应阈值，对光照不均更鲁棒
            binary = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY_INV, 11, 2
            )

            # 轻微闭运算，把按钮内部的文字/图标连起来
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
            morph = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=1)

            contours, _ = cv2.findContours(morph, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            detections = []
            for i, cnt in enumerate(contours):
                x, y, w, h = cv2.boundingRect(cnt)

                # 尺寸过滤
                if w < 30 or h < 20 or w > w_img * 0.5 or h > h_img * 0.4:
                    continue
                if w / h > 8 or h / w > 8:
                    continue

                # 填充度过滤（排除细线）
                area = cv2.contourArea(cnt)
                rect_area = w * h
                if rect_area <= 0 or area / rect_area < 0.25:
                    continue

                detections.append({
                    "id": f"ui_{i:03d}",
                    "name": "UI元素",
                    "type": "button",
                    "bbox": [int(x), int(y), int(w), int(h)],
                    "text": "",
                    "confidence": 0.55,
                    "source": ["ui_cv"],
                    "reason": "CV检测到矩形UI色块",
                })

            return self._nms(detections, threshold=0.5)[:15]

        except Exception as e:
            logger.error("UI detection failed: %s", e)
            return []

    def _nms(self, detections: List[Dict], threshold: float = 0.5) -> List[Dict]:
        if not detections:
            return []
        detections = sorted(detections, key=lambda x: x["confidence"], reverse=True)
        kept = []
        for det in detections:
            if not self._has_overlap(det, kept, threshold):
                kept.append(det)
        return kept

    def _has_overlap(self, det: Dict, kept: List[Dict], threshold: float) -> bool:
        x, y, w, h = det["bbox"]
        cx, cy = x + w / 2, y + h / 2

        for k in kept:
            kx, ky, kw, kh = k["bbox"]
            kcx, kcy = kx + kw / 2, ky + kh / 2

            # 中心点距离判断
            dist = ((cx - kcx) ** 2 + (cy - kcy) ** 2) ** 0.5
            max_dim = max(max(w, h), max(kw, kh))
            if dist < max_dim * 0.25:
                return True

            # IoU 判断
            ix1, iy1 = max(x, kx), max(y, ky)
            ix2, iy2 = min(x + w, kx + kw), min(y + h, ky + kh)
            if ix2 > ix1 and iy2 > iy1:
                inter = (ix2 - ix1) * (iy2 - iy1)
                union = w * h + kw * kh - inter
                if union > 0 and inter / union > threshold:
                    return True
        return False
