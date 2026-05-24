"""
Image Manager - Unified Entry Point

统一管理项目中的所有图片资源。
整合 FrameBuffer、TemplateStore、SampleStore 的功能。
"""

import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from config.project import ProjectPaths
from .frame_buffer import FrameBuffer, FrameEntry
from .template_store import TemplateStore
from .sample_store import SampleStore
from .review_packet_store import ReviewPacketStore, ReviewPacket


class ImageManager:
    """
    图片资源管理器（统一入口）。
    
    职责：
    1. 帧缓存管理（实时流帧、最近 N 帧）
    2. 模板管理（游戏 UI 元素模板）
    3. 样本管理（识别样本、hard samples）
    4. 视频帧提取（从录制视频提取关键帧）
    5. 区域裁剪工具
    
    使用方式:
        im = ImageManager(ProjectPaths.root())
        
        # 实时帧
        fid = im.add_frame(frame)  # 添加帧到缓存
        region = im.extract_region(fid, (0.84, 0.0, 1.0, 0.18))  # 裁剪区域
        
        # 模板
        template = im.load_template("avatar_icon")
        im.save_template("new_element", region_image)
        
        # 样本
        im.save_sample(frame, label="main_city", confidence=0.92)
        
        # 视频提取
        frames = im.extract_from_video("recordings/xxx.mp4", [10.0, 20.0, 30.0])
    """

    def __init__(self, project_root: Optional[Path] = None):
        """
        Args:
            project_root: 工程根目录。None 则使用当前 ProjectPaths.root()
        """
        if project_root is None:
            project_root = ProjectPaths.root()
        self.project_root = Path(project_root)

        # 初始化各子模块，使用统一数据目录
        cache_dir = ProjectPaths.cache_frames_dir()
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._frame_buffer = FrameBuffer(
            cache_dir=cache_dir,
            max_memory_frames=30,
            medium_frames=12,
            full_frames=12,
            max_disk_frames=300,
            disk_enabled=False,  # 默认不保存到磁盘，避免IO瓶颈
        )

        templates_dir = ProjectPaths.game_templates_dir()
        templates_dir.mkdir(parents=True, exist_ok=True)
        self._template_store = TemplateStore(templates_dir)

        samples_dir = self.project_root / "data" / "samples"
        samples_dir.mkdir(parents=True, exist_ok=True)
        self._sample_store = SampleStore(samples_dir)

        packets_dir = ProjectPaths.review_packets_dir()
        packets_dir.mkdir(parents=True, exist_ok=True)
        self._review_packet_store = ReviewPacketStore(packets_dir)

    # ================================================================== #
    #  Frame Buffer 代理
    # ================================================================== #

    def add_frame(
        self,
        frame: np.ndarray,
        timestamp: Optional[float] = None,
        save_to_disk: bool = False,
        source: str = "realtime",
    ) -> str:
        """添加一帧到缓存，返回 frame_id。"""
        return self._frame_buffer.add(
            frame, timestamp=timestamp, save_to_disk=save_to_disk, source=source
        )

    def get_full_frame(self, frame_id: str) -> Optional[np.ndarray]:
        """获取完整分辨率 BGR 帧。用于模板匹配、样本保存、精确裁剪。"""
        return self._frame_buffer.get_full(frame_id)

    def get_medium_frame(self, frame_id: str) -> Optional[np.ndarray]:
        """获取 1/4 尺寸 BGR 帧。用于预览、粗筛、候选区域分析。"""
        return self._frame_buffer.get_medium(frame_id)

    def get_light_frame(self, frame_id: str) -> Optional[np.ndarray]:
        """获取 64x64 灰度帧。只用于 diff / 稳定性判断 / 轻量特征。"""
        return self._frame_buffer.get_light(frame_id)

    def get_preview_frame(self, frame_id: str) -> Optional[np.ndarray]:
        """
        获取可展示帧，允许 full -> medium -> light fallback。
        仅用于 UI 预览、调试可视化，禁止用于识别链路。
        """
        return self._frame_buffer.get_preview(frame_id)

    def get_frame(self, frame_id: str) -> Optional[np.ndarray]:
        """
        兼容旧接口：只返回完整帧，避免误拿缩略图参与识别。

        推荐新代码显式调用 get_full_frame() / get_medium_frame() / get_light_frame()。
        """
        return self.get_full_frame(frame_id)

    def get_frame_entry(self, frame_id: str) -> Optional[FrameEntry]:
        """获取帧的元数据。"""
        return self._frame_buffer.get_entry(frame_id)

    def get_recent_frames(self, n: int = 1) -> List[str]:
        """获取最近 N 个 frame_id。"""
        return self._frame_buffer.get_recent(n)

    def get_recent_entries(self, n: int = 1) -> List[FrameEntry]:
        """获取最近 N 个帧的元数据。"""
        return self._frame_buffer.get_recent_entries(n)

    def get_frame_count(self) -> int:
        """当前缓存中的帧数。"""
        return self._frame_buffer.get_frame_count()

    def extract_region(
        self,
        frame_id: str,
        rect_ratio: tuple,
        margin: float = 0.0,
    ) -> Optional[np.ndarray]:
        """从指定帧裁剪区域。"""
        return self._frame_buffer.extract_region(frame_id, rect_ratio, margin)

    def compute_frame_diff(self, frame_id_a: str, frame_id_b: str) -> Optional[float]:
        """计算两帧的差异分数（0.0~1.0）。"""
        return self._frame_buffer.compute_frame_diff(frame_id_a, frame_id_b)

    def clear_frame_buffer(self):
        """清空帧缓存。"""
        self._frame_buffer.clear()

    def get_frame_buffer(self) -> FrameBuffer:
        """Return the live frame buffer for timeline-level detectors."""
        return self._frame_buffer

    def has_open_review_packet(self) -> bool:
        """Whether a pending / in_review packet blocks new packet creation."""
        return self._review_packet_store.has_open_packet()

    def get_open_review_packet(self) -> Optional[ReviewPacket]:
        """Return the current unfinished review packet, if any."""
        return self._review_packet_store.get_open_packet()

    def create_review_packet_from_segment(
        self,
        segment,
        source: str = "stable_segment",
        extra_meta: Optional[dict] = None,
    ) -> Optional[ReviewPacket]:
        """
        Persist a closed stable segment as a review packet.

        Returns None if another packet is still pending or in review.
        """
        if self.has_open_review_packet():
            return None

        frame_id = segment.representative_frame_id
        frame = self.get_full_frame(frame_id)
        if frame is None:
            frame = self.get_medium_frame(frame_id)
        if frame is None:
            raise RuntimeError(f"Representative frame is not available: {frame_id}")

        return self._review_packet_store.create_from_segment(
            segment,
            frame,
            source=source,
            extra_meta=extra_meta,
        )

    def start_review_packet(self, packet_id: str, reviewer: str = "human") -> ReviewPacket:
        """Mark a packet as in review."""
        return self._review_packet_store.start_review(packet_id, reviewer)

    def complete_review_packet(
        self,
        packet_id: str,
        reviewer: str,
        result: dict,
    ) -> ReviewPacket:
        """Complete a packet; only then may the next packet be created."""
        return self._review_packet_store.complete(packet_id, reviewer, result)

    def reject_review_packet(self, packet_id: str, reviewer: str, reason: str) -> ReviewPacket:
        """Reject a packet; rejected packets no longer block the queue."""
        return self._review_packet_store.reject(packet_id, reviewer, reason)

    def list_review_packets(self, status: Optional[str] = None) -> List[ReviewPacket]:
        """List review packets, optionally filtered by status."""
        return self._review_packet_store.list_packets(status)

    # ================================================================== #
    #  Template Store 代理
    # ================================================================== #

    def load_template(self, name: str) -> Optional[np.ndarray]:
        """加载模板图片。"""
        return self._template_store.load(name)

    def save_template(
        self,
        name: str,
        image: np.ndarray,
        overwrite: bool = True,
        metadata: Optional[dict] = None,
    ) -> Path:
        """保存模板图片。"""
        return self._template_store.save(name, image, overwrite, metadata)

    def delete_template(self, name: str):
        """删除模板。"""
        self._template_store.delete(name)

    def template_exists(self, name: str) -> bool:
        """检查模板是否存在。"""
        return self._template_store.exists(name)

    def list_templates(self) -> List[str]:
        """列出所有模板名称。"""
        return self._template_store.list_all()

    def get_template_meta(self, name: str) -> Optional[dict]:
        """获取模板元数据。"""
        return self._template_store.get_meta(name)

    def extract_template_from_frame(
        self,
        name: str,
        frame: np.ndarray,
        rect_ratio: tuple,
        metadata: Optional[dict] = None,
    ) -> Path:
        """从帧中裁剪区域并保存为模板。"""
        return self._template_store.extract_from_frame(name, frame, rect_ratio, metadata)

    # ================================================================== #
    #  Sample Store 代理
    # ================================================================== #

    def save_sample(
        self,
        image: np.ndarray,
        label: str,
        frame_id: Optional[str] = None,
        screen_name: Optional[str] = None,
        confidence: float = 0.0,
        source: str = "manual",
        extra_meta: Optional[dict] = None,
    ) -> str:
        """保存样本。"""
        return self._sample_store.save(
            image, label, frame_id, screen_name, confidence, source, extra_meta
        )

    def save_sample_region(
        self,
        full_frame: np.ndarray,
        label: str,
        rect_ratio: tuple,
        **kwargs,
    ) -> str:
        """从完整帧裁剪区域并保存为样本。"""
        return self._sample_store.save_region(full_frame, label, rect_ratio, **kwargs)

    def get_sample(self, sample_id: str) -> Optional[np.ndarray]:
        """加载样本图像。"""
        return self._sample_store.get(sample_id)

    def get_sample_meta(self, sample_id: str) -> Optional[dict]:
        """获取样本元数据。"""
        return self._sample_store.get_meta(sample_id)

    def list_samples(self, label: Optional[str] = None) -> List[str]:
        """列出样本。label=None 则列出所有。"""
        if label:
            return self._sample_store.list_by_label(label)
        return self._sample_store.list_all()

    def get_sample_labels(self) -> List[str]:
        """获取所有样本标签。"""
        return self._sample_store.get_labels()

    def delete_sample(self, sample_id: str):
        """删除样本。"""
        self._sample_store.delete(sample_id)

    # ================================================================== #
    #  视频帧提取
    # ================================================================== #

    def extract_from_video(
        self,
        video_path: Path,
        timestamps: List[float],
        save_as_samples: bool = False,
        sample_label: Optional[str] = None,
    ) -> List[Tuple[float, np.ndarray]]:
        """
        从视频提取指定时间戳的帧。
        
        Args:
            video_path: 视频文件路径
            timestamps: 时间戳列表（秒）
            save_as_samples: 是否同时保存为样本
            sample_label: 保存样本时的标签
        
        Returns:
            [(timestamp, frame), ...]
        """
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            print(f"[ImageManager] Cannot open video: {video_path}")
            return []

        results = []
        for ts in timestamps:
            cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000)
            ret, frame = cap.read()
            if ret and frame is not None:
                results.append((ts, frame))
                if save_as_samples and sample_label:
                    self.save_sample(
                        frame,
                        label=sample_label,
                        source="video_extraction",
                        extra_meta={"video": str(video_path), "timestamp": ts},
                    )

        cap.release()
        return results

    def extract_frames_uniform(
        self,
        video_path: Path,
        interval_seconds: float = 1.0,
        max_frames: int = 100,
    ) -> List[Tuple[float, np.ndarray]]:
        """
        按固定间隔从视频提取帧。
        
        Args:
            video_path: 视频文件路径
            interval_seconds: 间隔秒数
            max_frames: 最大提取帧数
        
        Returns:
            [(timestamp, frame), ...]
        """
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return []

        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = total_frames / fps if fps > 0 else 0

        timestamps = []
        t = 0.0
        while t < duration and len(timestamps) < max_frames:
            timestamps.append(t)
            t += interval_seconds

        cap.release()
        return self.extract_from_video(video_path, timestamps)

    # ================================================================== #
    #  工具方法
    # ================================================================== #

    @staticmethod
    def crop_region(
        frame: np.ndarray,
        rect_ratio: tuple,
        margin: float = 0.0,
    ) -> Optional[np.ndarray]:
        """
        静态方法：从帧中裁剪区域。
        
        Args:
            frame: 完整帧
            rect_ratio: (x1, y1, x2, y2) 相对坐标
            margin: 扩展边距
        """
        h, w = frame.shape[:2]
        x1 = max(0, int((rect_ratio[0] - margin) * w))
        y1 = max(0, int((rect_ratio[1] - margin) * h))
        x2 = min(w, int((rect_ratio[2] + margin) * w))
        y2 = min(h, int((rect_ratio[3] + margin) * h))

        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2].copy()

    @staticmethod
    def resize_to(frame: np.ndarray, target_size: Tuple[int, int]) -> np.ndarray:
        """将帧缩放到目标尺寸。"""
        return cv2.resize(frame, target_size)

    @staticmethod
    def to_gray(frame: np.ndarray) -> np.ndarray:
        """转为灰度图。"""
        if len(frame.shape) == 3:
            return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return frame

    def get_stats(self) -> dict:
        """获取资源统计信息。"""
        return {
            "frames_in_buffer": self.get_frame_count(),
            "templates": len(self.list_templates()),
            "samples_by_label": self._sample_store.count_by_label(),
            "total_samples": len(self._sample_store.list_all()),
        }
