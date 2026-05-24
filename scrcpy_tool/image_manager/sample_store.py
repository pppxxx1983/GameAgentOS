"""
Sample Store

保存识别过程中的样本（screenshot、区域、特征等），
用于后续学习、模板增强、hard sample 挖掘。
"""

import json
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np

from .image_codec import ImageCodec, SaveOptions, ImageFormat


class SampleStore:
    """
    样本管理器。
    
    样本 = 一张图片 + 标签 + 元数据
    
    目录结构:
        samples/
        ├── meta.json          # 所有样本的元数据索引
        ├── main_city/
        │   ├── 001.png
        │   └── 002.png
        ├── battle/
        │   └── 001.png
        └── unknown/
            └── 001.png
    """

    META_FILE = "meta.json"

    def __init__(self, samples_dir: Path):
        self.samples_dir = Path(samples_dir)
        self.samples_dir.mkdir(parents=True, exist_ok=True)

        # 元数据索引: sample_id -> info dict
        self._index: Dict[str, dict] = {}
        self._load_index()

    # ------------------------------------------------------------------ #
    #  保存样本
    # ------------------------------------------------------------------ #

    def save(
        self,
        image: np.ndarray,
        label: str,
        frame_id: Optional[str] = None,
        screen_name: Optional[str] = None,
        confidence: float = 0.0,
        source: str = "manual",
        extra_meta: Optional[dict] = None,
    ) -> str:
        """
        保存一个样本。
        
        Args:
            image: BGR 图像
            label: 样本标签（如 "main_city", "battle", "unknown"）
            frame_id: 来源帧ID
            screen_name: 识别的界面名称
            confidence: 识别置信度
            source: 来源（manual, auto_detect, vlm_teacher, user_correct）
            extra_meta: 额外元数据
        
        Returns:
            sample_id: 样本唯一ID
        """
        sample_id = f"{label}_{uuid.uuid4().hex[:8]}_{int(time.time())}"
        label_dir = self.samples_dir / self._sanitize_label(label)
        label_dir.mkdir(parents=True, exist_ok=True)

        # 样本用 JPG 保存，平衡质量与存储空间（90% 质量，肉眼几乎无损失）
        file_path = label_dir / f"{sample_id}.jpg"
        ImageCodec.save(
            file_path, image,
            SaveOptions(format=ImageFormat.JPG, quality=90)
        )

        meta = {
            "id": sample_id,
            "label": label,
            "file": str(file_path.relative_to(self.samples_dir)),
            "width": image.shape[1],
            "height": image.shape[0],
            "frame_id": frame_id,
            "screen_name": screen_name,
            "confidence": confidence,
            "source": source,
            "created_at": time.time(),
            **(extra_meta or {}),
        }

        self._index[sample_id] = meta
        self._save_index()

        return sample_id

    def save_region(
        self,
        full_frame: np.ndarray,
        label: str,
        rect_ratio: tuple,
        **kwargs,
    ) -> str:
        """
        从完整帧裁剪区域并保存为样本。
        
        Args:
            full_frame: 完整帧图像
            label: 样本标签
            rect_ratio: (x1, y1, x2, y2) 相对坐标
            **kwargs: 传递给 save() 的其他参数
        """
        h, w = full_frame.shape[:2]
        x1 = max(0, int(rect_ratio[0] * w))
        y1 = max(0, int(rect_ratio[1] * h))
        x2 = min(w, int(rect_ratio[2] * w))
        y2 = min(h, int(rect_ratio[3] * h))

        region = full_frame[y1:y2, x1:x2].copy()
        meta = {"rect": rect_ratio, **(kwargs.pop("extra_meta", {}) or {})}
        return self.save(region, label, extra_meta=meta, **kwargs)

    # ------------------------------------------------------------------ #
    #  查询样本
    # ------------------------------------------------------------------ #

    def get(self, sample_id: str) -> Optional[np.ndarray]:
        """根据ID加载样本图像。"""
        meta = self._index.get(sample_id)
        if not meta:
            return None

        file_path = self.samples_dir / meta["file"]
        if not file_path.exists():
            return None

        img = cv2.imread(str(file_path))
        return img

    def get_meta(self, sample_id: str) -> Optional[dict]:
        """获取样本元数据。"""
        return self._index.get(sample_id)

    def list_by_label(self, label: str) -> List[str]:
        """列出某标签下的所有样本ID。"""
        return [
            sid for sid, meta in self._index.items()
            if meta.get("label") == label
        ]

    def list_all(self) -> List[str]:
        """列出所有样本ID。"""
        return list(self._index.keys())

    def get_labels(self) -> List[str]:
        """获取所有标签列表。"""
        labels = {meta.get("label", "unknown") for meta in self._index.values()}
        return sorted(labels)

    def count_by_label(self) -> Dict[str, int]:
        """统计各标签的样本数量。"""
        counts = {}
        for meta in self._index.values():
            label = meta.get("label", "unknown")
            counts[label] = counts.get(label, 0) + 1
        return counts

    # ------------------------------------------------------------------ #
    #  删除 / 清理
    # ------------------------------------------------------------------ #

    def delete(self, sample_id: str):
        """删除样本。"""
        meta = self._index.pop(sample_id, None)
        if meta:
            file_path = self.samples_dir / meta["file"]
            if file_path.exists():
                file_path.unlink()
            self._save_index()

    def delete_by_label(self, label: str):
        """删除某标签下的所有样本。"""
        to_delete = self.list_by_label(label)
        for sid in to_delete:
            self.delete(sid)

    def clear(self):
        """清空所有样本。"""
        import shutil
        for subdir in self.samples_dir.iterdir():
            if subdir.is_dir():
                shutil.rmtree(subdir)
        self._index.clear()
        self._save_index()

    # ------------------------------------------------------------------ #
    #  导入 / 导出
    # ------------------------------------------------------------------ #

    def export_index(self, output_path: Optional[Path] = None) -> Path:
        """导出样本索引为 JSON。"""
        if output_path is None:
            output_path = self.samples_dir / self.META_FILE
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(self._index, f, ensure_ascii=False, indent=2)
        return output_path

    def import_index(self, index_path: Path):
        """从 JSON 导入样本索引。"""
        with open(index_path, "r", encoding="utf-8") as f:
            self._index = json.load(f)
        self._save_index()

    # ------------------------------------------------------------------ #
    #  Private helpers
    # ------------------------------------------------------------------ #

    def _sanitize_label(self, label: str) -> str:
        """清理标签名，确保可用作目录名。"""
        return "".join(c if c.isalnum() or c in "_-" else "_" for c in label)

    def _load_index(self):
        """加载索引文件。"""
        index_path = self.samples_dir / self.META_FILE
        if index_path.exists():
            try:
                with open(index_path, "r", encoding="utf-8") as f:
                    self._index = json.load(f)
            except Exception:
                self._index = {}
        else:
            self._index = {}

    def _save_index(self):
        """保存索引文件。"""
        index_path = self.samples_dir / self.META_FILE
        with open(index_path, "w", encoding="utf-8") as f:
            json.dump(self._index, f, ensure_ascii=False, indent=2)
