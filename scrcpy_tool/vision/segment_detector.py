"""
Segment Detector

将连续帧流聚类为语义段（stable / changing / transition），
并输出代表帧，供后续识别、样本沉淀、scene profile 生成使用。

核心语义：
- detect() 只返回"已闭合"的稳定段（段结束后至少出现一帧不稳定）。
- 同一 end_frame_id 的段不会重复输出（内部有去重状态）。
- 如果当前仍在 stable 中，返回 None，等待闭合。

使用方式:
    from vision.segment_detector import SegmentDetector, Segment

    detector = SegmentDetector()

    # 实时流：每来一帧调用一次
    for frame in stream:
        fb.add(frame)
        seg = detector.detect(fb)
        if seg is not None:
            # 稳定段刚结束，此时做识别/入库/写日志
            process_closed_segment(seg)
"""

import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np


@dataclass
class Segment:
    """一个连续帧段的语义描述。"""

    segment_id: str
    start_frame_id: str
    end_frame_id: str
    representative_frame_id: str
    duration_frames: int
    avg_diff: float
    phase: str  # "stable" | "changing" | "transition"
    frame_ids: List[str] = field(default_factory=list)
    extra: Dict = field(default_factory=dict)

    def to_dict(self) -> Dict:
        """序列化为字典，方便写日志/JSON。"""
        return {
            "segment_id": self.segment_id,
            "start_frame_id": self.start_frame_id,
            "end_frame_id": self.end_frame_id,
            "representative_frame_id": self.representative_frame_id,
            "duration_frames": self.duration_frames,
            "avg_diff": round(self.avg_diff, 4),
            "phase": self.phase,
            "frame_ids": self.frame_ids,
            **self.extra,
        }


class SegmentDetector:
    """
    段检测器。

    职责：
    1. 基于帧间差异，判断当前处于 stable / changing / transition 哪个 phase。
    2. 当 stable 段满足最小长度且已闭合时，输出 Segment 对象（含代表帧）。
    3. 支持区域加权 diff，更适合游戏 UI 稳定性判断。

    参数 tuning 建议（手机游戏 30fps）：
    - stable_threshold=0.05:  几乎无变化的静态画面
    - changing_threshold=0.15: 明显变化（动画、转场）
    - min_stable_frames=6:     约 200ms 稳定才确认（30fps * 6 = 200ms）
    """

    PHASE_STABLE = "stable"
    PHASE_CHANGING = "changing"
    PHASE_TRANSITION = "transition"

    def __init__(
        self,
        stable_threshold: float = 0.05,
        changing_threshold: float = 0.15,
        base_threshold: float = 0.12,
        min_stable_frames: int = 6,
        max_transition_frames: int = 10,
        use_weighted_diff: bool = True,
    ):
        """
        Args:
            stable_threshold: 帧间 diff 低于此值视为稳定
            changing_threshold: 帧间 diff 高于此值视为变化/转场
            base_threshold: 与基准帧 diff 上限（防止累积漂移）
            min_stable_frames: 最少多少帧连续稳定才输出段
            max_transition_frames: 超过此帧数仍不稳定，视为长时间变化
            use_weighted_diff: 是否使用区域加权 diff
        """
        self.stable_threshold = stable_threshold
        self.changing_threshold = changing_threshold
        self.base_threshold = base_threshold
        self.min_stable_frames = min_stable_frames
        self.max_transition_frames = max_transition_frames
        self.use_weighted_diff = use_weighted_diff

        # 去重状态：记录上次已输出的 end_frame_id，防止同一稳定段重复入库
        self._last_emitted_end_frame_id: Optional[str] = None

    # ------------------------------------------------------------------ #
    #  主接口：从 FrameBuffer 检测
    # ------------------------------------------------------------------ #

    def detect(
        self,
        frame_buffer,
        min_frames: Optional[int] = None,
    ) -> Optional[Segment]:
        """
        从 FrameBuffer 中检测最近的**已闭合**稳定段。

        闭合条件：稳定段之后必须出现至少一帧不稳定。
        如果当前仍在 stable 中（最新帧仍稳定），返回 None（等待闭合）。
        同一 end_frame_id 的段不会重复输出。

        注意：detect 使用整帧 diff（非加权），确保对任何区域的变化都敏感，
        不会在 changing 主要发生在中间区域时漏检。

        Args:
            frame_buffer: FrameBuffer 实例
            min_frames: 覆盖默认的 min_stable_frames

        Returns:
            Segment 对象（仅在闭合且未输出过时）或 None
        """
        min_frames = min_frames or self.min_stable_frames
        ids = frame_buffer.get_all_ids()
        if len(ids) < min_frames + 1:
            print(f"[SegmentDetector] detect SKIP: buffer too small ({len(ids)} < {min_frames + 1})")
            return None

        # detect 用整帧 diff，更敏感；phase 检测才用加权 diff
        diff_fn = frame_buffer.compute_frame_diff

        # Step 1: 从后往前找第一个"不稳定相邻帧对"。
        # 如果没有 -> 整个缓存都 stable -> 未闭合，不输出。
        break_idx = None
        for j in range(len(ids) - 1, 0, -1):
            d = diff_fn(ids[j - 1], ids[j])
            if d is not None and d >= self.stable_threshold:
                break_idx = j  # ids[j] 是不稳定帧，ids[j-1] 是稳定段候选末尾
                break

        if break_idx is None:
            print(f"[SegmentDetector] detect SKIP: no break found (all stable, not closed)")
            return None

        # Step 2: 在 break_idx 之前找连续 stable 段。
        # 先跳过 break_idx 前面的 trailing changing 帧（用 2 帧平均 diff 提高鲁棒性）。
        end_idx = break_idx - 1
        while end_idx >= 2:
            d1 = diff_fn(ids[end_idx - 2], ids[end_idx - 1])
            d2 = diff_fn(ids[end_idx - 1], ids[end_idx])
            avg = (d1 + d2) / 2.0 if d1 is not None and d2 is not None else float("inf")
            if avg < self.stable_threshold:
                break
            end_idx -= 1

        if end_idx < min_frames - 1:
            print(f"[SegmentDetector] detect SKIP: end_idx={end_idx} too short for min_frames={min_frames}")
            return None

        base_idx = end_idx
        stable_count = 0
        best_start = None

        for i in range(end_idx, -1, -1):
            prev_diff = diff_fn(ids[max(0, i - 1)], ids[i]) if i > 0 else 0.0
            base_diff = diff_fn(ids[base_idx], ids[i])

            if prev_diff is None or base_diff is None:
                break

            if prev_diff < self.stable_threshold and base_diff < self.base_threshold:
                stable_count += 1
                if stable_count >= min_frames:
                    best_start = i
            else:
                # 前面还有不稳定帧，闭合当前段
                if best_start is not None:
                    seg = self._build_segment(
                        ids, best_start, end_idx, diff_fn, self.PHASE_STABLE
                    )
                    if seg.end_frame_id != self._last_emitted_end_frame_id:
                        self._last_emitted_end_frame_id = seg.end_frame_id
                        return seg
                # 重置，继续往前找更早的段
                stable_count = 0
                base_idx = i
                best_start = None

        # Step 3: 扫到缓存开头仍 stable -> 缓存边界视为闭合
        if best_start is not None:
            seg = self._build_segment(
                ids, best_start, end_idx, diff_fn, self.PHASE_STABLE
            )
            if seg.end_frame_id != self._last_emitted_end_frame_id:
                self._last_emitted_end_frame_id = seg.end_frame_id
                return seg
            else:
                print(f"[SegmentDetector] detect SKIP: segment {seg.end_frame_id} already emitted")
        else:
            print(f"[SegmentDetector] detect SKIP: no stable run >= {min_frames} found "
                  f"(end_idx={end_idx}, stable_count={stable_count})")

        return None

    def detect_current_phase(
        self,
        frame_buffer,
        window_size: int = 4,
    ) -> str:
        """
        判断当前最新帧处于什么 phase（流式接口）。

        取最近 window_size 帧的加权平均 diff：
        - avg < stable_threshold  -> stable
        - avg > changing_threshold -> transition（如果持续短）或 changing（持续长）
        - 中间                     -> changing

        Args:
            frame_buffer: FrameBuffer 实例
            window_size: 考察最近多少帧

        Returns:
            "stable" | "changing" | "transition"
        """
        ids = frame_buffer.get_all_ids()
        if len(ids) < 2:
            return self.PHASE_STABLE

        diff_fn = self._get_diff_fn(frame_buffer)
        n = min(window_size, len(ids) - 1)
        diffs = []

        for i in range(1, n + 1):
            d = diff_fn(ids[-i - 1], ids[-i])
            if d is not None:
                diffs.append(d)

        if not diffs:
            return self.PHASE_STABLE

        avg_diff = float(np.mean(diffs))

        if avg_diff < self.stable_threshold:
            return self.PHASE_STABLE
        if avg_diff > self.changing_threshold:
            # 如果变化极大且帧数少，可能是转场；否则是持续变化
            if len(diffs) <= 2 and avg_diff > self.changing_threshold * 1.5:
                return self.PHASE_TRANSITION
            return self.PHASE_TRANSITION if len(ids) < self.max_transition_frames else self.PHASE_CHANGING
        return self.PHASE_CHANGING

    def pick_representative_frame_id(
        self,
        frame_buffer,
        frame_ids: List[str],
    ) -> str:
        """
        从一段帧中选择"代表帧"。

        策略：
        1. 优先选中间帧（避免段边界的过渡残留）。
        2. 如果有 phash 等特征，选与其他帧平均相似度最高的。
        目前用策略1（简单可靠）。
        """
        if not frame_ids:
            return ""
        # 中间帧
        mid = len(frame_ids) // 2
        return frame_ids[mid]

    def build_segment_from_frame_ids(
        self,
        frame_buffer,
        frame_ids: List[str],
        phase: str = PHASE_STABLE,
    ) -> Optional[Segment]:
        """Build a segment from an already collected stable frame run."""
        if len(frame_ids) < self.min_stable_frames:
            return None
        all_ids = frame_buffer.get_all_ids()
        positions = {fid: idx for idx, fid in enumerate(all_ids)}
        if any(fid not in positions for fid in frame_ids):
            return None
        start_idx = positions[frame_ids[0]]
        end_idx = positions[frame_ids[-1]]
        diff_fn = self._get_diff_fn(frame_buffer)
        return self._build_segment(all_ids, start_idx, end_idx, diff_fn, phase)

    # ------------------------------------------------------------------ #
    #  构建 Segment
    # ------------------------------------------------------------------ #

    def _build_segment(
        self,
        ids: List[str],
        start_idx: int,
        end_idx: int,
        diff_fn: Callable[[str, str], Optional[float]],
        phase: str,
    ) -> Segment:
        """根据起止索引构建 Segment 对象。"""
        frame_ids = ids[start_idx : end_idx + 1]
        duration = len(frame_ids)

        # 计算段内平均 diff
        diffs = []
        for i in range(1, duration):
            d = diff_fn(frame_ids[i - 1], frame_ids[i])
            if d is not None:
                diffs.append(d)
        avg_diff = float(np.mean(diffs)) if diffs else 0.0

        rep_id = self.pick_representative_frame_id(None, frame_ids)

        return Segment(
            segment_id=f"seg_{uuid.uuid4().hex[:8]}_{int(time.time())}",
            start_frame_id=frame_ids[0],
            end_frame_id=frame_ids[-1],
            representative_frame_id=rep_id,
            duration_frames=duration,
            avg_diff=avg_diff,
            phase=phase,
            frame_ids=frame_ids,
        )

    def _get_diff_fn(self, frame_buffer) -> Callable[[str, str], Optional[float]]:
        """获取 diff 函数。"""
        if self.use_weighted_diff and hasattr(frame_buffer, "compute_weighted_frame_diff"):
            return frame_buffer.compute_weighted_frame_diff
        return frame_buffer.compute_frame_diff
