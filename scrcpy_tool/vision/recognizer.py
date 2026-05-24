"""
Screen Recognizer

根据元素检测结果，判断当前处于哪个游戏界面。
支持状态机转移规则过滤。
"""

from typing import Dict, List, Optional, Tuple
import numpy as np

from .detector import ElementDetector
from .transition import TransitionDetector


class ScreenRecognizer:
    """
    界面识别器。
    
    根据检测到的元素，按屏幕定义的规则判断当前界面。
    支持转移规则约束（防止跳跃性误判）。
    """

    def __init__(
        self,
        screens_config: Dict[str, dict],
        transitions_config: Dict[str, List[str]],
        detector: ElementDetector,
        transition_detector: Optional[TransitionDetector] = None,
        global_threshold: float = 0.5,
    ):
        """
        Args:
            screens_config: {screen_name: {required: [...], min_match: int}}
            transitions_config: {from_screen: [to_screen, ...]}
            detector: 元素检测器实例
            transition_detector: 转场检测器（可选）
            global_threshold: 全局最低匹配分数
        """
        self.screens_config = screens_config
        self.transitions_config = transitions_config
        self.detector = detector
        self.transition_detector = transition_detector
        self.global_threshold = global_threshold

        self._last_screen: Optional[str] = None
        self._last_confidence: float = 0.0
        self._history: List[str] = []  # 最近识别结果历史
        self._history_max: int = 10

    def recognize(self, frame: np.ndarray) -> Dict:
        """
        识别当前画面所属界面。
        
        Returns:
            {
                "screen": 识别的界面名称,
                "confidence": 置信度 0.0~1.0,
                "elements": {element: score, ...},
                "is_transition": 是否在转场中,
                "raw_scores": {screen: score, ...},
            }
        """
        # 1. 检查是否在转场
        is_transition = False
        if self.transition_detector:
            is_transition = self.transition_detector.is_transition(frame)
            if is_transition:
                return {
                    "screen": self._last_screen or "transition",
                    "confidence": self._last_confidence,
                    "elements": {},
                    "is_transition": True,
                    "raw_scores": {},
                }

        # 2. 检测所有元素
        detections = self.detector.detect_all(frame)
        elements = {name: score for name, (found, score) in detections.items() if found}

        # 3. 计算每个 screen 的匹配分数
        raw_scores = {}
        for screen_name, screen_def in self.screens_config.items():
            required = screen_def.get("required", [])
            if not required:
                continue

            matched = sum(1 for e in required if detections.get(e, (False, 0))[0])
            score = matched / len(required)
            raw_scores[screen_name] = score

        # 4. 选择最佳匹配
        if not raw_scores:
            best_screen, best_score = "unknown", 0.0
        else:
            best_screen, best_score = max(raw_scores.items(), key=lambda x: x[1])

        # 5. 阈值过滤
        if best_score < self.global_threshold:
            result_screen = "unknown"
            result_confidence = best_score
        elif not self._is_valid_transition(self._last_screen, best_screen):
            # 转移非法，保持上一帧或 unknown
            result_screen = self._last_screen or "unknown"
            result_confidence = self._last_confidence
        else:
            result_screen = best_screen
            result_confidence = best_score

        # 6. 更新历史
        self._last_screen = result_screen
        self._last_confidence = result_confidence
        self._history.append(result_screen)
        if len(self._history) > self._history_max:
            self._history.pop(0)

        return {
            "screen": result_screen,
            "confidence": round(result_confidence, 3),
            "elements": elements,
            "is_transition": False,
            "raw_scores": {k: round(v, 3) for k, v in raw_scores.items()},
        }

    def _is_valid_transition(self, from_screen: Optional[str], to_screen: str) -> bool:
        """检查界面转移是否合法。"""
        if from_screen is None:
            return True
        if from_screen == to_screen:
            return True
        valid_targets = self.transitions_config.get(from_screen, [])
        return to_screen in valid_targets or to_screen == "unknown"

    def get_history(self) -> List[str]:
        """获取最近识别历史。"""
        return self._history.copy()

    def reset(self):
        """重置识别器状态。"""
        self._last_screen = None
        self._last_confidence = 0.0
        self._history.clear()
