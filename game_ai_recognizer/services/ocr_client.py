import os
import numpy as np
from PIL import Image
from typing import List, Dict
import logging

logger = logging.getLogger(__name__)


class OCRClient:
    """
    EasyOCR 封装。单例模式，避免重复加载模型。
    """
    _instance = None
    _reader = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, gpu: bool = False):
        if self._reader is None:
            import easyocr
            logger.info("Loading EasyOCR model (first time may download weights)...")
            try:
                self._reader = easyocr.Reader(
                    lang_list=['ch_sim', 'en'],
                    gpu=gpu,
                    verbose=False,
                )
                logger.info("EasyOCR ready.")
            except Exception as e:
                logger.error("EasyOCR model load/download failed: %s", e)
                logger.error("Please download models manually or check network connection.")
                self._reader = None

    def detect(self, image_path: str) -> List[Dict]:
        """
        返回 OCR 结果，每个元素包含:
        - bbox: [x, y, width, height]
        - text: 文字内容
        - confidence: 置信度
        """
        if self._reader is None:
            logger.warning("OCR reader not available, skip OCR detection.")
            return []
        try:
            image = Image.open(image_path).convert('RGB')
            np_image = np.array(image)
            results = self._reader.readtext(np_image)

            detections = []
            for r in results:
                # EasyOCR 返回: (bbox, text, confidence)
                # bbox: [[x1,y1],[x2,y2],[x3,y3],[x4,y4]]
                bbox, text, conf = r
                xs = [p[0] for p in bbox]
                ys = [p[1] for p in bbox]
                x_min, x_max = min(xs), max(xs)
                y_min, y_max = min(ys), max(ys)

                detections.append({
                    "bbox": [int(x_min), int(y_min), int(x_max - x_min), int(y_max - y_min)],
                    "text": text,
                    "confidence": float(conf),
                })
            return detections
        except Exception as e:
            logger.error("OCR detection failed: %s", e)
            return []
