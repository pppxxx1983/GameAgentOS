"""
Vision / Recognition Engine

识别引擎模块，负责：
- 元素检测 (ElementDetector)
- 界面识别 (ScreenRecognizer)
- 转场检测 (TransitionDetector)
- 模板匹配与特征提取

该模块不依赖任何游戏具体定义，只提供通用识别能力。
游戏相关的界面定义在 game/ 目录下。
"""

from .detector import ElementDetector
from .recognizer import ScreenRecognizer
from .transition import TransitionDetector
from .matcher import TemplateMatcher
from .extractor import FeatureExtractor
from .segment_detector import SegmentDetector, Segment

__all__ = [
    "ElementDetector",
    "ScreenRecognizer",
    "TransitionDetector",
    "TemplateMatcher",
    "FeatureExtractor",
    "SegmentDetector",
    "Segment",
]
