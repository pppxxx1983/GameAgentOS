"""
Video recorder using OpenCV VideoWriter.
"""
import os
import threading
import time
from datetime import datetime
from typing import Optional, Tuple

import cv2
import numpy as np


class VideoRecorder:
    """Record video frames to file."""

    def __init__(self, output_dir: str = "recordings", fps: float = 30.0):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)
        self.fps = fps
        self._writer: Optional[cv2.VideoWriter] = None
        self._recording = False
        self.current_file: Optional[str] = None
        self._frame_size: Optional[Tuple[int, int]] = None
        self._start_time: Optional[float] = None
        self._frames_written = 0
        self._last_frame: Optional[np.ndarray] = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._writer_thread: Optional[threading.Thread] = None

    def start(self, frame_size: Tuple[int, int], name: Optional[str] = None, start_time: Optional[float] = None):
        self._frame_size = frame_size
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if name:
            filename = f"{name}_{timestamp}.mp4"
        else:
            filename = f"video_{timestamp}.mp4"
        self.current_file = os.path.join(self.output_dir, filename)

        # Use mp4v codec for compatibility
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self._writer = cv2.VideoWriter(
            self.current_file,
            fourcc,
            self.fps,
            frame_size,
            isColor=True
        )
        self._start_time = start_time if start_time is not None else time.time()
        self._frames_written = 0
        self._last_frame = None
        self._stop_event.clear()
        self._recording = True
        self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._writer_thread.start()

    def get_start_time(self) -> Optional[float]:
        return getattr(self, '_start_time', None)

    def write(self, frame: np.ndarray):
        if not self._recording or not self._writer or self._start_time is None:
            return

        # Ensure correct size
        if self._frame_size and (frame.shape[1], frame.shape[0]) != self._frame_size:
            frame = cv2.resize(frame, self._frame_size)

        with self._lock:
            self._last_frame = frame.copy()

    def stop(self) -> Optional[str]:
        self._recording = False
        self._stop_event.set()
        if self._writer_thread and self._writer_thread.is_alive():
            self._writer_thread.join(timeout=2.0)
        self._writer_thread = None

        if self._writer:
            self._writer.release()
            self._writer = None
        return self.current_file

    def is_recording(self) -> bool:
        return self._recording

    def _writer_loop(self):
        interval = 1.0 / self.fps if self.fps > 0 else 1.0 / 30.0

        while not self._stop_event.is_set():
            self._write_due_frames()
            time.sleep(interval / 2)

        self._write_due_frames()

    def _write_due_frames(self):
        if not self._writer or self._start_time is None:
            return

        with self._lock:
            frame = None if self._last_frame is None else self._last_frame.copy()

        if frame is None:
            return

        elapsed = max(0.0, time.time() - self._start_time)
        target_frames = max(1, int(elapsed * self.fps))

        while self._frames_written < target_frames and self._writer:
            self._writer.write(frame)
            self._frames_written += 1
