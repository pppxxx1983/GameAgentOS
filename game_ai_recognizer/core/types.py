from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ClickableRegion:
    """可点击区域数据结构"""
    id: str
    name: str
    type: str                      # button, input, icon, close, back, menu, checkbox
    bbox: List[int]                # [x, y, width, height]
    center: List[int] = field(default_factory=list)
    text: str = ""
    confidence: float = 0.0
    source: List[str] = field(default_factory=list)   # ocr, vlm, ui_cv, rule
    reason: str = ""

    def __post_init__(self):
        if not self.center and self.bbox:
            x, y, w, h = self.bbox
            self.center = [x + w // 2, y + h // 2]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "bbox": self.bbox,
            "center": self.center,
            "text": self.text,
            "confidence": self.confidence,
            "source": self.source,
            "reason": self.reason,
        }


@dataclass
class AnalysisResult:
    """分析结果数据结构"""
    scene: str = "unknown"
    state: str = "unknown"
    clickables: List[ClickableRegion] = field(default_factory=list)
    debug_image: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "scene": self.scene,
            "state": self.state,
            "clickables": [c.to_dict() for c in self.clickables],
            "debug_image": self.debug_image,
        }
