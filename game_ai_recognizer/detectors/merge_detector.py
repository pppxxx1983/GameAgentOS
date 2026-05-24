from typing import List, Dict
import logging

logger = logging.getLogger(__name__)


class MergeDetector:
    """
    合并多个检测器的结果，按空间位置去重，合并 source 和 confidence。
    """

    def merge(self, *detection_lists: List[Dict]) -> List[Dict]:
        all_regions = []
        for regions in detection_lists:
            all_regions.extend(regions)

        if not all_regions:
            return []

        # 按置信度降序
        all_regions.sort(key=lambda x: x.get("confidence", 0), reverse=True)

        merged = []
        for region in all_regions:
            if not self._is_duplicate(region, merged):
                merged.append(region)

        # 重新分配 ID
        for i, m in enumerate(merged):
            m["id"] = f"click_{i + 1:03d}"

        return merged

    def _is_duplicate(self, region: Dict, existing: List[Dict], iou_threshold: float = 0.5) -> bool:
        x, y, w, h = region["bbox"]
        cx, cy = x + w / 2, y + h / 2

        for ex in existing:
            ex1, ey1, ew, eh = ex["bbox"]
            ecx, ecy = ex1 + ew / 2, ey1 + eh / 2

            # 1. 中心点距离阈值（小目标优先）
            dist = ((cx - ecx) ** 2 + (cy - ecy) ** 2) ** 0.5
            max_dim = max(max(w, h), max(ew, eh))
            if dist < max_dim * 0.3:
                self._update_existing(ex, region)
                return True

            # 2. IoU 阈值
            inter_x1 = max(x, ex1)
            inter_y1 = max(y, ey1)
            inter_x2 = min(x + w, ex1 + ew)
            inter_y2 = min(y + h, ey1 + eh)

            if inter_x2 > inter_x1 and inter_y2 > inter_y1:
                inter_area = (inter_x2 - inter_x1) * (inter_y2 - inter_y1)
                union_area = w * h + ew * eh - inter_area
                iou = inter_area / union_area if union_area > 0 else 0
                if iou > iou_threshold:
                    self._update_existing(ex, region)
                    return True

        return False

    def _update_existing(self, target: Dict, source: Dict):
        """合并两个检测结果的信息到 target"""
        target["source"] = list(set(target.get("source", []) + source.get("source", [])))
        target["confidence"] = max(target.get("confidence", 0), source.get("confidence", 0))
        if source.get("text") and not target.get("text"):
            target["text"] = source["text"]
        # 如果 source 有名字但 target 是默认名字，也继承
        if source.get("name") and target.get("name") in ("", "UI元素", "未知元素"):
            target["name"] = source["name"]
