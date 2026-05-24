"""
Transition Detector

检测屏幕是否处于转场/变化中。
转场期间不做界面识别，避免误判。
"""

import cv2
import numpy as np
from typing import Optional, Tuple


class TransitionDetector:
    """
    转场检测器。
    
    通过比较连续帧的差异来判断是否在转场。
    转场包括：页面切换、Loading、动画播放等。
    """

    def __init__(
        self,
        diff_threshold: float = 0.15,
        transition_cooldown: int = 5,
        check_size: Tuple[int, int] = (64, 64),
    ):
        """
        Args:
            diff_threshold: 帧间差异阈值，超过视为大变化
            transition_cooldown: 检测到变化后，持续多少帧认为是转场
            check_size: 缩小到该尺寸后计算差异（加速）
        """
        self.diff_threshold = diff_threshold
        self.transition_cooldown = transition_cooldown
        self.check_size = check_size

        self._prev_frame: Optional[np.ndarray] = None
        self._transition_frames: int = 0

    def is_transition(self, frame: np.ndarray) -> bool:
        """
        判断当前帧是否处于转场中。
        
        Returns:
            True: 正在转场，不应做界面识别
            False: 画面稳定，可以做识别
        """
        # 缩放到小图
        small = cv2.resize(frame, self.check_size)

        if self._prev_frame is None:
            self._prev_frame = small
            return False

        # 计算归一化平均差异
        diff = np.mean(np.abs(small.astype(float) - self._prev_frame.astype(float))) / 255.0
        self._prev_frame = small

        if diff > self.diff_threshold:
            self._transition_frames = self.transition_cooldown
            return True

        if self._transition_frames > 0:
            self._transition_frames -= 1
            return True

        return False

    def reset(self):
        """重置状态，通常在切换视频源时调用。"""
        self._prev_frame = None
        self._transition_frames = 0
