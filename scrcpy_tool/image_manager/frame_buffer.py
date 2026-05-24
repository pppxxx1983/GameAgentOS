"""
Frame Buffer - 帧缓存（分层存储，优化内存）

保存最近 N 帧，采用分层策略：
- 轻量层：64x64 灰度，存 30 帧（用于稳定段检测、帧间diff）
- 中等层：原图 1/4 尺寸，存 5 帧（用于快速预览、候选区域提取）
- 原图层：完整分辨率，只存 1 帧（用于模板匹配、特征提取）

内存占用估算（1080x2400 手机）：
  轻量层 30帧: 30 * 4KB   = 120KB
  中等层  5帧:  5 * 460KB = 2.3MB
  原图层  1帧:  1 * 7.4MB = 7.4MB
  总计: ~10MB

使用方式:
    fb = FrameBuffer()
    fb.add(frame)  # 自动分层存储
    
    # 稳定段检测（用轻量层，快）
    diff = fb.compute_frame_diff(-1, -2)  # 最后两帧比较
    
    # 模板匹配（用原图层，精）
    full_frame = fb.get_full_frame(-1)  # 最新完整帧
    
    # 快速预览（用中等层）
    preview = fb.get_medium_frame(-1)
"""

import time
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, OrderedDict as OrderedDictType, Tuple
from collections import OrderedDict

import cv2
import numpy as np

from .image_codec import ImageCodec, SaveOptions, ImageFormat


@dataclass
class FrameEntry:
    """单帧的分层元数据。"""
    frame_id: str
    timestamp: float
    width: int
    height: int
    # 各层是否可用
    has_light: bool = False   # 64x64 灰度
    has_medium: bool = False  # 1/4 尺寸
    has_full: bool = False    # 完整分辨率
    # 轻量特征
    phash: Optional[int] = None
    mean_brightness: float = 0.0
    edge_density: float = 0.0


class FrameBuffer:
    """
    分层帧缓存。

    核心参数（可配置）:
    - light_frames: 轻量层保存多少帧（默认30，用于稳定段检测）
    - medium_frames: 中等层保存多少帧（默认5，用于区域提取）
    - full_frames: 原图层保存多少帧（默认1，用于精确匹配）
    """

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        light_frames: int = 30,    # 稳定段检测需要至少6帧确认 + 缓冲
        medium_frames: int = 5,    # 提取几个候选区域
        full_frames: int = 1,      # 精确匹配只需要最新帧
        disk_enabled: bool = False,
        max_disk_frames: int = 300,
        max_memory_frames: Optional[int] = None,  # 兼容旧接口映射到 light_frames
    ):
        # 兼容旧接口：如果传了 max_memory_frames，用它覆盖 light_frames
        if max_memory_frames is not None:
            light_frames = max_memory_frames

        self.cache_dir = cache_dir
        self.light_frames = light_frames
        self.medium_frames = medium_frames
        self.full_frames = full_frames
        self.disk_enabled = disk_enabled
        self.max_disk_frames = max_disk_frames

        # 三层存储（都用 OrderedDict 实现 LRU）
        # 轻量层: frame_id -> 64x64 灰度图
        self._light: OrderedDictType[str, np.ndarray] = OrderedDict()
        # 中等层: frame_id -> 1/4 尺寸彩色图
        self._medium: OrderedDictType[str, np.ndarray] = OrderedDict()
        # 原图层: frame_id -> 完整分辨率彩色图
        self._full: OrderedDictType[str, np.ndarray] = OrderedDict()

        # 元数据索引
        self._entries: OrderedDictType[str, FrameEntry] = OrderedDict()

        if self.disk_enabled and self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    #  添加帧
    # ------------------------------------------------------------------

    def add(
        self,
        frame: np.ndarray,
        timestamp: Optional[float] = None,
        source: str = "realtime",
        save_to_disk: bool = False,
    ) -> str:
        """
        添加一帧，自动分层存储。

        Returns:
            frame_id: 唯一标识符
        """
        if timestamp is None:
            timestamp = time.time()

        h, w = frame.shape[:2]
        frame_id = self._make_frame_id(frame, timestamp)

        # === 轻量层: 64x64 灰度 + 特征 ===
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        light = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
        self._light[frame_id] = light
        self._light.move_to_end(frame_id)

        # 计算轻量特征
        phash = self._compute_phash(gray)
        edge = cv2.Canny(light, 50, 150)
        edge_density = float(np.count_nonzero(edge)) / (64 * 64)

        # === 中等层: 1/4 尺寸彩色 ===
        if self.medium_frames > 0:
            med_w, med_h = w // 4, h // 4
            medium = cv2.resize(frame, (med_w, med_h), interpolation=cv2.INTER_AREA)
            self._medium[frame_id] = medium
            self._medium.move_to_end(frame_id)

        # === 原图层: 完整分辨率 ===
        if self.full_frames > 0:
            self._full[frame_id] = frame.copy()
            self._full.move_to_end(frame_id)

        # 保存元数据
        entry = FrameEntry(
            frame_id=frame_id,
            timestamp=timestamp,
            width=w,
            height=h,
            has_light=True,
            has_medium=self.medium_frames > 0,
            has_full=self.full_frames > 0,
            phash=phash,
            mean_brightness=float(np.mean(gray)) / 255.0,
            edge_density=edge_density,
        )
        self._entries[frame_id] = entry
        self._entries.move_to_end(frame_id)

        # 可选：保存到磁盘（异步/缓冲可后续优化）
        if save_to_disk and self.disk_enabled and self.cache_dir:
            self._save_frame_to_disk(frame_id, frame)

        # 清理超量帧
        self._prune()

        return frame_id

    # ------------------------------------------------------------------
    #  获取帧（按层）
    # ------------------------------------------------------------------

    def get_light(self, frame_id: str) -> Optional[np.ndarray]:
        """获取轻量层（64x64 灰度）。"""
        return self._light.get(frame_id)

    def get_medium(self, frame_id: str) -> Optional[np.ndarray]:
        """获取中等层（1/4 尺寸彩色）。"""
        return self._medium.get(frame_id)

    def get_full(self, frame_id: str) -> Optional[np.ndarray]:
        """获取原图层（完整分辨率）。"""
        return self._full.get(frame_id)

    def get_preview(self, frame_id: str) -> Optional[np.ndarray]:
        """
        返回可展示的帧图像，允许 full -> medium -> light fallback。

        警告：此接口仅用于 UI 预览、调试可视化，**禁止用于识别、模板匹配、样本保存**。
        识别链路必须显式调用 get_full() / get_medium() / get_light()。
        """
        frame = self.get_full(frame_id)
        if frame is not None:
            return frame
        frame = self.get_medium(frame_id)
        if frame is not None:
            return frame
        return self.get_light(frame_id)

    def get_entry(self, frame_id: str) -> Optional[FrameEntry]:
        """获取帧元数据。"""
        return self._entries.get(frame_id)

    # 支持负索引（-1 表示最新）
    def _resolve_id(self, index: int) -> Optional[str]:
        """将索引转换为 frame_id。负索引从末尾开始。"""
        ids = list(self._entries.keys())
        if not ids:
            return None
        try:
            return ids[index]
        except IndexError:
            return None

    def get_light_by_index(self, index: int = -1) -> Optional[np.ndarray]:
        """按索引获取轻量层（-1=最新, -2=倒数第二）。"""
        fid = self._resolve_id(index)
        return self.get_light(fid) if fid else None

    def get_full_by_index(self, index: int = -1) -> Optional[np.ndarray]:
        """按索引获取原图层。"""
        fid = self._resolve_id(index)
        return self.get_full(fid) if fid else None

    # ------------------------------------------------------------------
    #  批量查询
    # ------------------------------------------------------------------

    def get_recent_ids(self, n: int = 1) -> List[str]:
        """获取最近 N 个 frame_id（从新到旧）。"""
        return list(self._entries.keys())[-n:]

    def get_recent(self, n: int = 1) -> List[str]:
        """get_recent_ids 的别名，兼容 ImageManager 接口。"""
        return self.get_recent_ids(n)

    def get_all_ids(self) -> List[str]:
        """获取缓存中所有 frame_id（按时间顺序）。"""
        return list(self._entries.keys())

    def get_recent_entries(self, n: int = 1) -> List[FrameEntry]:
        """获取最近 N 个帧的元数据。"""
        return list(self._entries.values())[-n:]

    def get_all_entries(self) -> List[FrameEntry]:
        return list(self._entries.values())

    def get_frame_count(self) -> int:
        return len(self._entries)

    # ------------------------------------------------------------------
    #  稳定段检测工具（只用轻量层，极快）
    # ------------------------------------------------------------------

    def compute_frame_diff(self, id_a: str, id_b: str) -> Optional[float]:
        """
        计算两帧差异（0.0~1.0）。
        使用轻量层 64x64 灰度，非常快。
        """
        light_a = self._light.get(id_a)
        light_b = self._light.get(id_b)
        if light_a is None or light_b is None:
            return None
        diff = np.mean(np.abs(light_a.astype(float) - light_b.astype(float))) / 255.0
        return float(diff)

    def compute_weighted_frame_diff(
        self,
        id_a: str,
        id_b: str,
        weight_mask: Optional[np.ndarray] = None,
    ) -> Optional[float]:
        """
        计算区域加权差异（0.0~1.0）。

        默认权重偏向边缘 UI 区域（顶部/底部/左右），中间动态区域权重低，
        更适合游戏场景的稳定性判断。

        Args:
            weight_mask: 64x64 的浮点权重矩阵，None 则用默认游戏 UI 权重
        """
        light_a = self._light.get(id_a)
        light_b = self._light.get(id_b)
        if light_a is None or light_b is None:
            return None

        if weight_mask is None:
            weight_mask = self._default_ui_weight_mask()

        diff = np.abs(light_a.astype(float) - light_b.astype(float)) / 255.0
        weighted_diff = float(np.sum(diff * weight_mask) / np.sum(weight_mask))
        return weighted_diff

    @staticmethod
    def _default_ui_weight_mask(size: int = 64) -> np.ndarray:
        """
        生成默认游戏 UI 权重掩码。

        权重分布（基于手机游戏常见布局）：
        - 顶部 0~15%: 状态栏/标题，权重 1.5
        - 底部 85~100%: 导航/操作栏，权重 1.5
        - 左右边缘 0~10%, 90~100%: 边缘 UI，权重 1.2
        - 中间区域: 动态内容，权重 0.5
        """
        mask = np.ones((size, size), dtype=np.float32) * 0.5
        h15 = int(size * 0.15)
        h85 = int(size * 0.85)
        w10 = int(size * 0.10)
        w90 = int(size * 0.90)

        # 顶部高权重
        mask[:h15, :] = 1.5
        # 底部高权重
        mask[h85:, :] = 1.5
        # 左右边缘
        mask[:, :w10] = np.maximum(mask[:, :w10], 1.2)
        mask[:, w90:] = np.maximum(mask[:, w90:], 1.2)

        return mask

    def compute_diff_by_index(self, idx_a: int = -2, idx_b: int = -1) -> Optional[float]:
        """按索引计算差异（默认比较倒数第二帧和最后一帧）。"""
        id_a = self._resolve_id(idx_a)
        id_b = self._resolve_id(idx_b)
        if id_a is None or id_b is None:
            return None
        return self.compute_frame_diff(id_a, id_b)

    def get_stable_segment(
        self,
        stable_threshold: float = 0.05,
        base_threshold: float = 0.12,
        min_stable_frames: int = 6,
        use_weighted: bool = True,
    ) -> Optional[Tuple[str, str]]:
        """
        从缓存中找最近的稳定段。

        从最新帧往前扫描，找到连续 stable_threshold 的帧。
        
        Args:
            use_weighted: 是否使用区域加权 diff（更适游戏 UI）
        
        Returns:
            (start_frame_id, end_frame_id) 或 None
        """
        ids = list(self._entries.keys())
        if len(ids) < min_stable_frames:
            return None

        diff_fn = self.compute_weighted_frame_diff if use_weighted else self.compute_frame_diff

        # 从最新帧往前扫
        end_idx = len(ids) - 1
        base_idx = end_idx

        stable_count = 0
        for i in range(end_idx, -1, -1):
            prev_diff = diff_fn(ids[max(0, i-1)], ids[i])
            base_diff = diff_fn(ids[base_idx], ids[i])

            if prev_diff is None or base_diff is None:
                break

            if prev_diff < stable_threshold and base_diff < base_threshold:
                stable_count += 1
                if stable_count >= min_stable_frames:
                    # 找到稳定段: [i, end_idx]
                    return (ids[i], ids[end_idx])
            else:
                # 不稳定，重置
                stable_count = 0
                base_idx = i

        return None

    # ------------------------------------------------------------------
    #  区域裁剪（自动选择最合适的层）
    # ------------------------------------------------------------------

    def extract_region(
        self,
        frame_id: str,
        rect_ratio: tuple,
        margin: float = 0.0,
        use_layer: str = "auto",  # auto / full / medium
    ) -> Optional[np.ndarray]:
        """
        从指定帧裁剪区域。

        Args:
            use_layer: 使用哪一层裁剪
                auto - 有原图用原图，否则用中等层
                full - 强制用原图（精确匹配）
                medium - 用中等层（速度快，预览用）
        """
        frame = None
        if use_layer == "auto":
            frame = self.get_full(frame_id)
            if frame is None:
                frame = self.get_medium(frame_id)
        elif use_layer == "full":
            frame = self.get_full(frame_id)
        elif use_layer == "medium":
            frame = self.get_medium(frame_id)

        if frame is None:
            return None

        h, w = frame.shape[:2]
        x1 = max(0, int((rect_ratio[0] - margin) * w))
        y1 = max(0, int((rect_ratio[1] - margin) * h))
        x2 = min(w, int((rect_ratio[2] + margin) * w))
        y2 = min(h, int((rect_ratio[3] + margin) * h))

        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2].copy()

    # ------------------------------------------------------------------
    #  存储报告
    # ------------------------------------------------------------------

    def get_memory_usage(self) -> Dict:
        """获取内存使用详情。"""
        def sizeof(data_dict):
            total = 0
            for arr in data_dict.values():
                total += arr.nbytes
            return total

        return {
            "light_count": len(self._light),
            "light_mb": round(sizeof(self._light) / 1024 / 1024, 2),
            "medium_count": len(self._medium),
            "medium_mb": round(sizeof(self._medium) / 1024 / 1024, 2),
            "full_count": len(self._full),
            "full_mb": round(sizeof(self._full) / 1024 / 1024, 2),
            "total_mb": round((sizeof(self._light) + sizeof(self._medium) + sizeof(self._full)) / 1024 / 1024, 2),
        }

    def print_memory_usage(self):
        usage = self.get_memory_usage()
        print("-" * 40)
        print(f"FrameBuffer Memory Usage")
        print(f"  Light  ({self.light_frames:2d} max): {usage['light_count']:2d} frames, {usage['light_mb']:6.2f} MB")
        print(f"  Medium ({self.medium_frames:2d} max): {usage['medium_count']:2d} frames, {usage['medium_mb']:6.2f} MB")
        print(f"  Full   ({self.full_frames:2d} max): {usage['full_count']:2d} frames, {usage['full_mb']:6.2f} MB")
        print(f"  Total: {usage['total_mb']:.2f} MB")
        print("-" * 40)

    # ------------------------------------------------------------------
    #  清理
    # ------------------------------------------------------------------

    def clear(self):
        """清空所有缓存。"""
        self._light.clear()
        self._medium.clear()
        self._full.clear()
        self._entries.clear()

    # ------------------------------------------------------------------
    #  Private
    # ------------------------------------------------------------------

    def _prune(self):
        """淘汰超量帧，并同步更新 FrameEntry 状态。"""
        while len(self._light) > self.light_frames:
            oldest, _ = self._light.popitem(last=False)
            self._medium.pop(oldest, None)
            self._full.pop(oldest, None)
            self._entries.pop(oldest, None)

        while len(self._medium) > self.medium_frames:
            oldest, _ = self._medium.popitem(last=False)
            entry = self._entries.get(oldest)
            if entry:
                entry.has_medium = False

        while len(self._full) > self.full_frames:
            oldest, _ = self._full.popitem(last=False)
            entry = self._entries.get(oldest)
            if entry:
                entry.has_full = False

    def _save_frame_to_disk(self, frame_id: str, frame: np.ndarray):
        """将帧保存到磁盘缓存。"""
        if not self.cache_dir:
            return
        path = self.cache_dir / f"{frame_id}.jpg"
        cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

        # 清理超量磁盘帧
        if self.max_disk_frames > 0:
            jpg_files = sorted(self.cache_dir.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
            while len(jpg_files) > self.max_disk_frames:
                oldest = jpg_files.pop(0)
                oldest.unlink(missing_ok=True)

    def _make_frame_id(self, frame: np.ndarray, timestamp: float) -> str:
        data_hash = hashlib.md5(frame.tobytes()[:1024]).hexdigest()[:8]
        time_str = f"{timestamp:.6f}"
        return f"frm_{time_str}_{data_hash}"

    @staticmethod
    def _compute_phash(gray: np.ndarray, hash_size: int = 8) -> int:
        resized = cv2.resize(gray, (32, 32))
        dct = cv2.dct(np.float32(resized))
        dct_low = dct[:hash_size, :hash_size]
        avg = (dct_low.sum() - dct_low[0, 0]) / (hash_size * hash_size - 1)
        bits = []
        for i in range(hash_size):
            for j in range(hash_size):
                if (i, j) == (0, 0):
                    continue
                bits.append(1 if dct_low[i, j] > avg else 0)
        return sum(b << i for i, b in enumerate(bits))
