"""
Replay window - play recorded video with event overlay and mouse interaction.
Supports left-click drag to record swipes and right-click to record taps.
"""
import json
import time
from typing import List, Optional, Dict, Tuple

import numpy as np
import cv2
from PySide6.QtCore import Qt, QTimer, Signal, Slot, QPoint, QRect
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor, QPen, QMouseEvent
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QSlider, QFileDialog, QListWidget, QListWidgetItem,
    QMessageBox, QSplitter
)


class VideoLabel(QLabel):
    """Video display label that captures mouse events for replay interaction."""

    # Signals: (video_x, video_y, current_time)
    tap_recorded = Signal(float, float, float)
    swipe_started = Signal(float, float, float)
    swipe_finished = Signal(float, float, float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("background-color: black; color: white;")
        self.setMinimumSize(640, 480)
        self.setMouseTracking(True)

        self._video_size = (1080, 1920)
        self._current_time = 0.0

        # Mouse tracking for swipe recording
        self._mouse_pressed = False
        self._mouse_start_pos: Optional[QPoint] = None
        self._mouse_start_video: Optional[Tuple[float, float]] = None
        self._is_dragging = False
        self._drag_threshold = 5  # pixels

    def set_video_size(self, width: int, height: int):
        self._video_size = (width, height)

    def set_current_time(self, t: float):
        self._current_time = t

    def _get_video_rect(self) -> QRect:
        """Return the rectangle where the video is actually drawn (centered, aspect-fit)."""
        label_w = self.width()
        label_h = self.height()
        video_w, video_h = self._video_size
        if video_w == 0 or video_h == 0:
            return QRect(0, 0, label_w, label_h)
        scale = min(label_w / video_w, label_h / video_h)
        new_w = int(video_w * scale)
        new_h = int(video_h * scale)
        x = (label_w - new_w) // 2
        y = (label_h - new_h) // 2
        return QRect(x, y, new_w, new_h)

    def _widget_to_video(self, pos: QPoint) -> Optional[Tuple[float, float]]:
        """Convert widget coordinates to video frame coordinates."""
        rect = self._get_video_rect()
        if not rect.contains(pos):
            return None
        rel_x = (pos.x() - rect.x()) / rect.width()
        rel_y = (pos.y() - rect.y()) / rect.height()
        video_x = rel_x * self._video_size[0]
        video_y = rel_y * self._video_size[1]
        return (video_x, video_y)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._mouse_pressed = True
            self._mouse_start_pos = event.pos()
            self._is_dragging = False
            self._mouse_start_video = self._widget_to_video(event.pos())
        elif event.button() == Qt.RightButton:
            coords = self._widget_to_video(event.pos())
            if coords:
                self.tap_recorded.emit(coords[0], coords[1], self._current_time)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._mouse_pressed and self._mouse_start_pos:
            dist = (event.pos() - self._mouse_start_pos).manhattanLength()
            if dist > self._drag_threshold and not self._is_dragging:
                self._is_dragging = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and self._mouse_pressed:
            end_coords = self._widget_to_video(event.pos())
            if end_coords and self._mouse_start_video:
                if self._is_dragging:
                    # Emit swipe
                    self.swipe_finished.emit(
                        self._mouse_start_video[0],
                        self._mouse_start_video[1],
                        end_coords[0],
                        end_coords[1],
                        self._current_time,
                    )
                else:
                    # Short drag counts as tap
                    self.tap_recorded.emit(
                        self._mouse_start_video[0],
                        self._mouse_start_video[1],
                        self._current_time,
                    )
            self._mouse_pressed = False
            self._mouse_start_pos = None
            self._mouse_start_video = None
            self._is_dragging = False
        super().mouseReleaseEvent(event)


class ReplayWidget(QWidget):
    """Replay recorded video with touch event overlay and mouse interaction."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Replay")
        self.setMinimumSize(900, 750)

        self._cap: Optional[cv2.VideoCapture] = None
        self._events: List[dict] = []
        self._recorded_events: List[dict] = []
        self._duration = 0.0
        self._fps = 30.0
        self._playing = False
        self._current_time = 0.0
        self._play_start_time = 0.0
        self._video_size = (1080, 1920)
        self._display_size = (1080, 1920)  # original phone screen size from JSON
        self._frame = None

        self._init_ui()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_timer)

    def _init_ui(self):
        layout = QVBoxLayout(self)

        # Video display with mouse interaction
        self._video_label = VideoLabel(self)
        self._video_label.tap_recorded.connect(self._on_tap_recorded)
        self._video_label.swipe_finished.connect(self._on_swipe_finished)
        layout.addWidget(self._video_label, stretch=1)

        # Controls
        ctrl = QHBoxLayout()
        self._btn_open = QPushButton("Open Video")
        self._btn_open.clicked.connect(self._open_file)
        self._btn_play = QPushButton("Play")
        self._btn_play.clicked.connect(self._toggle_play)
        self._btn_stop = QPushButton("Stop")
        self._btn_stop.clicked.connect(self._stop)
        self._slider = QSlider(Qt.Horizontal)
        self._slider.sliderPressed.connect(self._on_slider_pressed)
        self._slider.sliderMoved.connect(self._seek)
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._lbl_time = QLabel("00:00 / 00:00")

        ctrl.addWidget(self._btn_open)
        ctrl.addWidget(self._btn_play)
        ctrl.addWidget(self._btn_stop)
        ctrl.addWidget(self._slider, stretch=1)
        ctrl.addWidget(self._lbl_time)
        layout.addLayout(ctrl)

        # Recording controls
        record_ctrl = QHBoxLayout()
        self._btn_save_recorded = QPushButton("Save Recorded Events")
        self._btn_save_recorded.clicked.connect(self._save_recorded_events)
        self._btn_clear_recorded = QPushButton("Clear Recorded")
        self._btn_clear_recorded.clicked.connect(self._clear_recorded)
        self._lbl_recorded_count = QLabel("Recorded: 0")
        record_ctrl.addWidget(self._btn_save_recorded)
        record_ctrl.addWidget(self._btn_clear_recorded)
        record_ctrl.addWidget(self._lbl_recorded_count)
        record_ctrl.addStretch()
        layout.addLayout(record_ctrl)

        # Splitter for event lists
        splitter = QSplitter(Qt.Horizontal)

        # Original event list
        original_group = QWidget()
        original_layout = QVBoxLayout(original_group)
        original_layout.setContentsMargins(0, 0, 0, 0)
        original_layout.addWidget(QLabel("Original Events"))
        self._event_list = QListWidget()
        self._event_list.setMaximumHeight(150)
        original_layout.addWidget(self._event_list)
        splitter.addWidget(original_group)

        # Recorded event list
        recorded_group = QWidget()
        recorded_layout = QVBoxLayout(recorded_group)
        recorded_layout.setContentsMargins(0, 0, 0, 0)
        recorded_layout.addWidget(QLabel("Recorded Events (drag/click on video)"))
        self._recorded_list = QListWidget()
        self._recorded_list.setMaximumHeight(150)
        recorded_layout.addWidget(self._recorded_list)
        splitter.addWidget(recorded_group)

        layout.addWidget(splitter)

    def _open_file(self):
        video_path, _ = QFileDialog.getOpenFileName(
            self, "Open Video", "recordings", "Videos (*.mp4 *.avi)"
        )
        if not video_path:
            return

        # Try to find matching JSON event file
        json_path = video_path.rsplit(".", 1)[0] + ".json"
        if not json_path or not self._load_events(json_path):
            json_path, _ = QFileDialog.getOpenFileName(
                self, "Open Events JSON", "recordings", "JSON (*.json)"
            )
            self._load_events(json_path)

        self._load_video(video_path)

    def _load_video(self, path: str):
        if self._cap:
            self._cap.release()
        self._cap = cv2.VideoCapture(path)
        if not self._cap.isOpened():
            self._video_label.setText("Failed to open video")
            return

        self._fps = self._cap.get(cv2.CAP_PROP_FPS) or 30.0
        total_frames = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames > 0:
            self._duration = total_frames / self._fps
        else:
            # Fallback for formats where frame count is unavailable
            self._duration = self._estimate_duration()
        self._video_size = (
            int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        )
        if self._fps <= 0:
            self._fps = 30.0
        self._video_label.set_video_size(self._video_size[0], self._video_size[1])
        self._slider.setMaximum(max(0, int(self._duration * 1000)))
        self._current_time = 0
        self._update_time_label()
        self._read_frame()

    def _load_events(self, path: str) -> bool:
        if not path:
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._events = data.get("events", [])
            # Use saved display size; fallback to video size or event max
            dw = data.get("display_width")
            dh = data.get("display_height")
            if dw and dh:
                self._display_size = (dw, dh)
            elif self._events:
                # Fallback: infer from max event coordinates
                max_x = max((ev.get("x", 0) for ev in self._events), default=1)
                max_y = max((ev.get("y", 0) for ev in self._events), default=1)
                self._display_size = (int(max_x), int(max_y))
            self._update_event_list()
            return True
        except Exception as e:
            return False

    def _update_event_list(self):
        self._event_list.clear()
        for ev in self._events:
            t = ev.get("time", 0)
            text = f"[{t:.2f}s] {ev.get('type', '?')} ({ev.get('x', 0):.0f}, {ev.get('y', 0):.0f})"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, ev)
            self._event_list.addItem(item)

    def _update_recorded_list(self):
        self._recorded_list.clear()
        for ev in self._recorded_events:
            t = ev.get("time", 0)
            ev_type = ev.get("type", "?")
            if ev_type == "swipe":
                text = (f"[{t:.2f}s] swipe "
                        f"({ev.get('x1', 0):.0f},{ev.get('y1', 0):.0f}) -> "
                        f"({ev.get('x2', 0):.0f},{ev.get('y2', 0):.0f})")
            else:
                text = f"[{t:.2f}s] {ev_type} ({ev.get('x', 0):.0f}, {ev.get('y', 0):.0f})"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, ev)
            self._recorded_list.addItem(item)
        self._lbl_recorded_count.setText(f"Recorded: {len(self._recorded_events)}")

    @Slot(float, float, float)
    def _on_tap_recorded(self, x: float, y: float, t: float):
        ev = {"type": "tap", "x": x, "y": y, "time": t, "source": "replay"}
        self._recorded_events.append(ev)
        self._update_recorded_list()

    @Slot(float, float, float, float, float)
    def _on_swipe_finished(self, x1: float, y1: float, x2: float, y2: float, t: float):
        ev = {
            "type": "swipe",
            "x1": x1, "y1": y1,
            "x2": x2, "y2": y2,
            "time": t,
            "source": "replay"
        }
        self._recorded_events.append(ev)
        self._update_recorded_list()

    def _save_recorded_events(self):
        if not self._recorded_events:
            QMessageBox.information(self, "No Events", "No recorded events to save.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Recorded Events", "recordings/recorded_events.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"events": self._recorded_events}, f, indent=2, ensure_ascii=False)
            QMessageBox.information(self, "Saved", f"Saved {len(self._recorded_events)} events to {path}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save: {e}")

    def _clear_recorded(self):
        self._recorded_events.clear()
        self._update_recorded_list()

    def _toggle_play(self):
        if self._playing:
            self._pause()
        else:
            self._play()

    def _play(self):
        if not self._cap:
            return
        self._current_time = self._slider.value() / 1000.0
        ms = int(self._current_time * 1000)
        ok = self._cap.set(cv2.CAP_PROP_POS_MSEC, ms)
        if not ok:
            frame_idx = int(ms * self._fps / 1000)
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        self._video_label.set_current_time(self._current_time)
        self._update_time_label()
        self._playing = True
        self._btn_play.setText("Pause")
        self._play_start_time = time.time() - self._current_time
        self._timer.start(1)

    def _pause(self):
        self._playing = False
        self._btn_play.setText("Play")
        self._timer.stop()

    def _stop(self):
        self._pause()
        self._current_time = 0
        if self._cap:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        self._read_frame()
        self._slider.setValue(0)
        self._update_time_label()

    def _seek(self, ms: int):
        self._current_time = ms / 1000.0
        if self._cap:
            ok = self._cap.set(cv2.CAP_PROP_POS_MSEC, ms)
            if not ok:
                # Fallback to frame-based seek
                frame_idx = int(ms * self._fps / 1000)
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        self._read_frame()
        self._update_time_label()
        if self._playing:
            self._play_start_time = time.time() - self._current_time

    def _on_slider_pressed(self):
        # Pause playback when user starts dragging the slider
        if self._playing:
            self._pause()

    def _on_slider_released(self):
        # When user releases slider, update current time for label
        self._video_label.set_current_time(self._current_time)

    def _on_timer(self):
        if not self._playing or not self._cap:
            return

        ret, frame = self._cap.read()
        if not ret:
            self._pause()
            self._btn_play.setText("Play")
            return

        raw_time = self._get_current_time()
        if raw_time < self._current_time:
            # VideoCapture timestamp went backwards or reset;
            # progress frame-by-frame to avoid jumping to start
            self._current_time += 1.0 / self._fps
        else:
            self._current_time = raw_time

        # Overlay events
        frame = self._overlay_events(frame, self._current_time)
        self._display_frame(frame)
        self._video_label.set_current_time(self._current_time)

        self._slider.setValue(int(self._current_time * 1000))
        self._update_time_label()

        # Dynamic interval: schedule next frame so playback stays at real speed
        target_next = self._current_time + 1.0 / self._fps
        actual_now = time.time() - self._play_start_time
        delay_ms = max(1, int((target_next - actual_now) * 1000))
        self._timer.setInterval(delay_ms)

    def _read_frame(self):
        if not self._cap:
            return
        ret, frame = self._cap.read()
        if not ret:
            return

        self._current_time = self._get_current_time()

        # Overlay events
        frame = self._overlay_events(frame, self._current_time)
        self._display_frame(frame)
        self._video_label.set_current_time(self._current_time)

    def _get_current_time(self) -> float:
        """Get current playback time in seconds using the most reliable method."""
        if not self._cap:
            return 0.0
        msec = self._cap.get(cv2.CAP_PROP_POS_MSEC)
        if msec > 0:
            return msec / 1000.0
        # Fallback: estimate from frame position
        frame_idx = self._cap.get(cv2.CAP_PROP_POS_FRAMES)
        if frame_idx > 0:
            return max(0.0, (frame_idx - 1) / self._fps)
        return 0.0

    def _estimate_duration(self) -> float:
        """Estimate video duration when CAP_PROP_FRAME_COUNT is unavailable."""
        if not self._cap:
            return 0.0
        old_pos = self._cap.get(cv2.CAP_PROP_POS_MSEC)
        last_time = 0.0
        frame_count = 0
        while True:
            ret = self._cap.grab()
            if not ret:
                break
            t = self._cap.get(cv2.CAP_PROP_POS_MSEC)
            if t > last_time:
                last_time = t
            frame_count += 1
            if frame_count > 10000:  # Safety limit
                break
        # Restore position
        self._cap.set(cv2.CAP_PROP_POS_MSEC, old_pos)
        return last_time / 1000.0

    def _overlay_events(self, frame: np.ndarray, current_time: float):
        h, w = frame.shape[:2]
        window_start = current_time - 0.3
        window_end = current_time + 0.1
        dw, dh = self._display_size

        # Draw current playback time at top-left
        time_text = f"{current_time:.2f}s"
        cv2.putText(frame, time_text, (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2, cv2.LINE_AA)

        # Original events (red for phone, green for pc)
        for ev in self._events:
            t = ev.get("time", 0)
            if window_start <= t <= window_end:
                x = ev.get("x", 0)
                y = ev.get("y", 0)
                px = int(x / dw * w)
                py = int(y / dh * h)
                source = ev.get("source", "phone")
                color = (0, 255, 0) if source == "pc" else (0, 0, 255)
                cv2.circle(frame, (px, py), 12, color, 2)
                cv2.circle(frame, (px, py), 3, color, -1)
                # Draw event timestamp next to the dot
                label = f"{t:.2f}s"
                cv2.putText(frame, label, (px + 15, py + 5),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)

        # Recorded events (orange)
        for ev in self._recorded_events:
            t = ev.get("time", 0)
            if window_start <= t <= window_end:
                ev_type = ev.get("type", "")
                if ev_type == "swipe":
                    x1 = ev.get("x1", 0)
                    y1 = ev.get("y1", 0)
                    x2 = ev.get("x2", 0)
                    y2 = ev.get("y2", 0)
                    p1x = int(x1 / self._video_size[0] * w)
                    p1y = int(y1 / self._video_size[1] * h)
                    p2x = int(x2 / self._video_size[0] * w)
                    p2y = int(y2 / self._video_size[1] * h)
                    cv2.arrowedLine(frame, (p1x, p1y), (p2x, p2y), (255, 165, 0), 2, tipLength=0.2)
                    label = f"{t:.2f}s"
                    cv2.putText(frame, label, (p1x + 15, p1y + 5),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 165, 0), 1, cv2.LINE_AA)
                else:
                    x = ev.get("x", 0)
                    y = ev.get("y", 0)
                    px = int(x / self._video_size[0] * w)
                    py = int(y / self._video_size[1] * h)
                    cv2.circle(frame, (px, py), 12, (255, 165, 0), 2)
                    cv2.circle(frame, (px, py), 3, (255, 165, 0), -1)
                    label = f"{t:.2f}s"
                    cv2.putText(frame, label, (px + 15, py + 5),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 165, 0), 1, cv2.LINE_AA)

        return frame

    def _display_frame(self, frame: np.ndarray):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg)

        # Scale to fit the label while keeping aspect ratio
        label_w = self._video_label.width()
        label_h = self._video_label.height()
        scaled = pixmap.scaled(label_w, label_h, Qt.KeepAspectRatio, Qt.FastTransformation)
        self._video_label.setPixmap(scaled)

    def _update_time_label(self):
        def fmt(t):
            m = int(t) // 60
            s = int(t) % 60
            return f"{m:02d}:{s:02d}"
        self._lbl_time.setText(f"{fmt(self._current_time)} / {fmt(self._duration)}")

    def closeEvent(self, event):
        self._pause()
        if self._cap:
            self._cap.release()
        event.accept()
