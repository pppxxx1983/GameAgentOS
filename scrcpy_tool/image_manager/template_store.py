"""
Template Store

管理游戏 UI 元素模板图片的加载、保存、更新。
"""

import cv2
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import json

from .image_codec import ImageCodec, SaveOptions, ImageFormat


class TemplateStore:
    """
    模板管理器。
    
    负责：
    - 从工程目录加载模板图片
    - 保存新模板
    - 按元素名索引模板
    - 模板元数据管理（创建时间、来源、版本等）
    """

    META_FILE = "templates_meta.json"

    def __init__(self, templates_dir: Path):
        self.templates_dir = Path(templates_dir)
        self.templates_dir.mkdir(parents=True, exist_ok=True)

        # 内存中的模板缓存: name -> np.ndarray
        self._cache: Dict[str, np.ndarray] = {}

        # 元数据: name -> dict
        self._meta: Dict[str, dict] = {}
        self._load_meta()

    # ------------------------------------------------------------------ #
    #  加载 / 保存
    # ------------------------------------------------------------------ #

    def load(self, name: str) -> Optional[np.ndarray]:
        """加载指定模板。优先从内存缓存读取。"""
        if name in self._cache:
            return self._cache[name].copy()

        path = self._get_path(name)
        if not path.exists():
            return None

        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None:
            return None

        self._cache[name] = img
        return img.copy()

    def save(
        self,
        name: str,
        image: np.ndarray,
        overwrite: bool = True,
        metadata: Optional[dict] = None,
    ) -> Path:
        """
        保存模板图片（PNG 无损，确保匹配精度）。
        
        Args:
            name: 模板名称（不含扩展名）
            image: BGR 格式的 numpy 数组
            overwrite: 是否覆盖已有模板
            metadata: 可选元数据（来源帧、裁剪区域、创建时间等）
        """
        path = self._get_path(name)
        if path.exists() and not overwrite:
            raise FileExistsError(f"Template already exists: {path}")

        # 模板用 PNG 无损保存，确保匹配精度
        ImageCodec.save(
            path, image,
            SaveOptions(format=ImageFormat.PNG, png_compression=3)
        )
        self._cache[name] = image.copy()

        # 更新元数据
        import time
        meta = {
            "name": name,
            "file": path.name,
            "width": image.shape[1],
            "height": image.shape[0],
            "updated_at": time.time(),
            **(metadata or {}),
        }
        self._meta[name] = meta
        self._save_meta()

        return path

    def delete(self, name: str):
        """删除模板。"""
        path = self._get_path(name)
        if path.exists():
            path.unlink()
        self._cache.pop(name, None)
        self._meta.pop(name, None)
        self._save_meta()

    def exists(self, name: str) -> bool:
        """检查模板是否存在。"""
        if name in self._cache:
            return True
        return self._get_path(name).exists()

    # ------------------------------------------------------------------ #
    #  批量操作
    # ------------------------------------------------------------------ #

    def list_all(self) -> List[str]:
        """列出所有模板名称。"""
        names = set(self._meta.keys())
        for path in self.templates_dir.glob("*.png"):
            names.add(path.stem)
        return sorted(names)

    def load_all(self) -> Dict[str, np.ndarray]:
        """加载所有模板。"""
        result = {}
        for name in self.list_all():
            img = self.load(name)
            if img is not None:
                result[name] = img
        return result

    def get_meta(self, name: str) -> Optional[dict]:
        """获取模板元数据。"""
        return self._meta.get(name)

    def get_size(self, name: str) -> Optional[Tuple[int, int]]:
        """获取模板尺寸 (width, height)。"""
        meta = self._meta.get(name)
        if meta:
            return (meta.get("width"), meta.get("height"))

        img = self.load(name)
        if img is not None:
            return (img.shape[1], img.shape[0])
        return None

    def reload(self):
        """清空内存缓存，强制从磁盘重新加载。"""
        self._cache.clear()
        self._load_meta()

    # ------------------------------------------------------------------ #
    #  从视频/帧提取模板
    # ------------------------------------------------------------------ #

    def extract_from_frame(
        self,
        name: str,
        frame: np.ndarray,
        rect_ratio: tuple,
        metadata: Optional[dict] = None,
    ) -> Path:
        """
        从帧中裁剪区域并保存为模板。
        
        Args:
            name: 模板名称
            frame: 完整帧图像
            rect_ratio: (x1, y1, x2, y2) 相对坐标
            metadata: 额外元数据
        """
        h, w = frame.shape[:2]
        x1 = int(rect_ratio[0] * w)
        y1 = int(rect_ratio[1] * h)
        x2 = int(rect_ratio[2] * w)
        y2 = int(rect_ratio[3] * h)

        region = frame[y1:y2, x1:x2].copy()
        meta = {
            "source": "frame_extraction",
            "rect": rect_ratio,
            **(metadata or {}),
        }
        return self.save(name, region, metadata=meta)

    def extract_from_video(
        self,
        name: str,
        video_path: Path,
        timestamp: float,
        rect_ratio: tuple,
        metadata: Optional[dict] = None,
    ) -> Optional[Path]:
        """
        从视频指定时间戳提取区域并保存为模板。
        
        Args:
            name: 模板名称
            video_path: 视频文件路径
            timestamp: 时间戳（秒）
            rect_ratio: 裁剪区域
            metadata: 额外元数据
        """
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return None

        cap.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
        ret, frame = cap.read()
        cap.release()

        if not ret or frame is None:
            return None

        meta = {
            "source": "video_extraction",
            "video": str(video_path),
            "timestamp": timestamp,
            "rect": rect_ratio,
            **(metadata or {}),
        }
        return self.extract_from_frame(name, frame, rect_ratio, meta)

    # ------------------------------------------------------------------ #
    #  Private helpers
    # ------------------------------------------------------------------ #

    def _get_path(self, name: str) -> Path:
        """获取模板文件路径（模板固定用 PNG）。"""
        return self.templates_dir / f"{name}.png"

    def _load_meta(self):
        """加载元数据文件。"""
        meta_path = self.templates_dir / self.META_FILE
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    self._meta = json.load(f)
            except Exception:
                self._meta = {}
        else:
            self._meta = {}

    def _save_meta(self):
        """保存元数据文件。"""
        meta_path = self.templates_dir / self.META_FILE
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(self._meta, f, ensure_ascii=False, indent=2)
