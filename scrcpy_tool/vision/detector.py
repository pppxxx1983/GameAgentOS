"""
Element Detector

检测游戏画面中的特定 UI 元素是否存在。
基于预定义的模板和位置配置进行检测。
"""

import cv2
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .matcher import TemplateMatcher


class ElementDetector:
    """
    元素检测器。
    
    根据游戏配置中的元素定义，在画面指定区域进行模板匹配。
    """

    def __init__(
        self,
        elements_config: Dict[str, dict],
        templates_dir: Path,
        default_method: str = TemplateMatcher.METHOD_TM,
    ):
        """
        Args:
            elements_config: {element_name: {rect, template, threshold, ...}}
            templates_dir: 模板图片存放目录
            default_method: 默认匹配算法
        """
        self.elements_config = elements_config
        self.templates_dir = Path(templates_dir)
        self.default_method = default_method
        self._templates: Dict[str, np.ndarray] = {}
        self._matchers: Dict[str, TemplateMatcher] = {}

        self._load_templates()

    def _load_templates(self):
        """预加载所有模板图片。"""
        for name, config in self.elements_config.items():
            template_path = self.templates_dir / config.get("template", f"{name}.png")
            if template_path.exists():
                img = cv2.imread(str(template_path), cv2.IMREAD_COLOR)
                if img is not None:
                    self._templates[name] = img
                    method = config.get("method", self.default_method)
                    self._matchers[name] = TemplateMatcher(method)

    def detect(self, frame: np.ndarray, element_name: str) -> Tuple[bool, float]:
        """
        检测单个元素是否存在。
        
        Returns:
            (是否检测到, 匹配分数)
        """
        if element_name not in self.elements_config:
            return False, 0.0

        if element_name not in self._templates:
            return False, 0.0

        config = self.elements_config[element_name]
        region = self._crop_region(frame, config["rect"])
        template = self._templates[element_name]
        matcher = self._matchers[element_name]

        score = matcher.match(region, template)
        threshold = config.get("threshold", 0.80)

        return score >= threshold, score

    def detect_all(self, frame: np.ndarray) -> Dict[str, Tuple[bool, float]]:
        """
        检测所有已配置的元素。
        
        Returns:
            {element_name: (是否检测到, 匹配分数)}
        """
        results = {}
        for name in self.elements_config:
            results[name] = self.detect(frame, name)
        return results

    def detect_batch(
        self, frame: np.ndarray, element_names: List[str]
    ) -> Dict[str, Tuple[bool, float]]:
        """批量检测指定元素。"""
        return {name: self.detect(frame, name) for name in element_names}

    @staticmethod
    def _crop_region(
        frame: np.ndarray,
        rect_ratio: List[float],
        margin: float = 0.0,
    ) -> np.ndarray:
        """
        按相对坐标裁剪区域。
        
        Args:
            frame: 原始画面
            rect_ratio: [x1, y1, x2, y2]，值为 0.0~1.0
            margin: 扩展边距比例
        """
        h, w = frame.shape[:2]
        x1 = max(0, int((rect_ratio[0] - margin) * w))
        y1 = max(0, int((rect_ratio[1] - margin) * h))
        x2 = min(w, int((rect_ratio[2] + margin) * w))
        y2 = min(h, int((rect_ratio[3] + margin) * h))
        return frame[y1:y2, x1:x2]

    def reload_templates(self):
        """重新加载模板（模板更新后调用）。"""
        self._templates.clear()
        self._matchers.clear()
        self._load_templates()
