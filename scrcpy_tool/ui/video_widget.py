"""
Video display widget with touch overlay and PC-to-phone control.
"""
import time
from typing import List, Optional

import numpy as np
import cv2
from PySide6.QtCore import Qt, QPoint, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPixmap, QPainter, QPen, QColor, QMouseEvent, QFont
from PySide6.QtWidgets import QWidget

from utils.touch_parser import TouchEvent, EventType


class VideoWidget(QWidget):
    """Display video frames with touch markers and forward PC input to phone."""

    pc_tap = Signal(float, float)       # x, y in phone coordinates
    pc_swipe = Signal(float, float, float, float, int)  # x1,y1,x2,y2,duration_ms
    pc_drag = Signal(float, float)      # x, y during drag (real-time)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 480)
        self.setMouseTracking(True)

        self._current_frame: Optional[np.ndarray] = None
        self._display_pixmap: Optional[QPixmap] = None

        # Coordinate systems:
        # - phone_size: Android input coordinate space. With scrcpy control this
        #   follows the current video frame size, including rotation.
        # - video_size: actual video frame size from scrcpy.
        self._phone_size = (1080, 1920)
        self._video_size = (1080, 1920)

        # PC input tracking (while mouse is pressed)
        self._mouse_pressed = False
        self._mouse_start_pos: Optional[QPoint] = None
        self._mouse_last_pos: Optional[QPoint] = None
        self._drag_start_phone_pos: Optional[tuple] = None
        self._is_dragging = False
        self._drag_threshold = 10  # pixels

        # Persistent PC tap/swipe visual markers with fade-out
        self._pc_markers: List[dict] = []

        # Touch markers (phone touch events) with fade-out
        self._touch_timer = QTimer(self)
        self._touch_timer.timeout.connect(self._fade_touches)
        self._touch_timer.start(50)
        self._touch_display_duration = 0.5
        self._touch_markers: List[dict] = []

        # Debug: current mouse position in phone coords (for display)
        self._debug_phone_pos: Optional[tuple] = None
        self._debug_mode = True  # Show coordinate overlay

        self.setStyleSheet("background-color: black;")

    def set_phone_size(self, width: int, height: int):
        """Set original Android screen resolution."""
        self._phone_size = (width, height)

    def set_video_size(self, width: int, height: int):
        """Set actual video frame resolution (may differ from phone size)."""
        self._video_size = (width, height)

    @Slot(np.ndarray)
    def update_frame(self, frame: np.ndarray):
        if frame is None:
            return
        # Update video size based on actual frame
        h, w = frame.shape[:2]
        if (w, h) != self._video_size:
            self._video_size = (w, h)
            self._phone_size = (w, h)
            print(f"[VideoWidget] Video size updated: {self._video_size}")
        self._current_frame = frame.copy()
        self._draw_overlay()
        self.update()

    def _phone_to_video(self, px: float, py: float) -> tuple:
        """Convert phone screen coordinates to video frame coordinates."""
        if self._phone_size[0] == 0 or self._phone_size[1] == 0:
            return (px, py)
        vx = px * self._video_size[0] / self._phone_size[0]
        vy = py * self._video_size[1] / self._phone_size[1]
        return (vx, vy)

    def _video_to_phone(self, vx: float, vy: float) -> tuple:
        """Convert video frame coordinates to phone screen coordinates."""
        if self._video_size[0] == 0 or self._video_size[1] == 0:
            return (vx, vy)
        px = vx * self._phone_size[0] / self._video_size[0]
        py = vy * self._phone_size[1] / self._video_size[1]
        return (px, py)

    def _draw_overlay(self):
        if self._current_frame is None:
            return

        img = self._current_frame.copy()
        h, w = img.shape[:2]
        current_time = time.time()

        # 鈹€鈹€ PC input indicator (while mouse is pressed) 鈹€鈹€
        if self._mouse_pressed and self._mouse_last_pos:
            phone_pos = self._widget_to_phone(self._mouse_last_pos)
            if phone_pos is not None:
                px, py = phone_pos
                vx, vy = self._phone_to_video(px, py)
                wx = int(vx / self._video_size[0] * w)
                wy = int(vy / self._video_size[1] * h)
                cv2.circle(img, (wx, wy), 15, (0, 255, 0), 2)
                if self._is_dragging and self._drag_start_phone_pos:
                    svx, svy = self._phone_to_video(*self._drag_start_phone_pos)
                    sx = int(svx / self._video_size[0] * w)
                    sy = int(svy / self._video_size[1] * h)
                    cv2.line(img, (sx, sy), (wx, wy), (0, 255, 0), 2)

        # 鈹€鈹€ Debug overlay: show current mouse phone coordinates 鈹€鈹€
        if self._debug_mode and self._debug_phone_pos and not self._mouse_pressed:
            vx, vy = self._phone_to_video(*self._debug_phone_pos)
            cx = int(vx / self._video_size[0] * w)
            cy = int(vy / self._video_size[1] * h)
            # Draw crosshair
            cv2.line(img, (cx - 20, cy), (cx + 20, cy), (0, 255, 255), 1)
            cv2.line(img, (cx, cy - 20), (cx, cy + 20), (0, 255, 255), 1)
            # Draw text
            text = f"Phone: ({int(self._debug_phone_pos[0])}, {int(self._debug_phone_pos[1])})"
            cv2.putText(img, text, (cx + 25, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)

        # 鈹€鈹€ Persistent PC tap/swipe markers (fade-out) 鈹€鈹€
        active_pc = []
        for marker in self._pc_markers:
            age = current_time - marker["time"]
            if age < self._touch_display_duration:
                alpha = 1.0 - age / self._touch_display_duration
                color = marker.get("color", (0, 255, 0))
                thickness = max(1, int(4 * alpha))

                if marker["type"] == "tap":
                    vx, vy = self._phone_to_video(marker["x"], marker["y"])
                    wx_pos = int(vx / self._video_size[0] * w)
                    wy_pos = int(vy / self._video_size[1] * h)
                    radius = max(5, int(20 * alpha))
                    cv2.circle(img, (wx_pos, wy_pos), radius, color, thickness)
                    cv2.circle(img, (wx_pos, wy_pos), 3, color, -1)

                elif marker["type"] == "swipe":
                    svx, svy = self._phone_to_video(marker["x1"], marker["y1"])
                    evx, evy = self._phone_to_video(marker["x2"], marker["y2"])
                    sx = int(svx / self._video_size[0] * w)
                    sy = int(svy / self._video_size[1] * h)
                    ex = int(evx / self._video_size[0] * w)
                    ey = int(evy / self._video_size[1] * h)
                    cv2.arrowedLine(img, (sx, sy), (ex, ey), color, thickness, tipLength=0.15)
                    cv2.circle(img, (sx, sy), 10, color, thickness)
                    cv2.circle(img, (ex, ey), 10, color, -1)

                active_pc.append(marker)
        self._pc_markers = active_pc

        # 鈹€鈹€ Phone touch markers (fade-out) 鈹€鈹€
        active_markers = []
        for marker in self._touch_markers:
            age = current_time - marker["time"]
            if age < self._touch_display_duration:
                alpha = 1.0 - age / self._touch_display_duration
                vx, vy = self._phone_to_video(marker["x"], marker["y"])
                wx_pos = int(vx / self._video_size[0] * w)
                wy_pos = int(vy / self._video_size[1] * h)
                radius = max(5, int(20 * alpha))
                color = marker.get("color", (0, 0, 255))
                cv2.circle(img, (wx_pos, wy_pos), radius, color, 2)
                cv2.circle(img, (wx_pos, wy_pos), 3, color, -1)
                active_markers.append(marker)

        self._touch_markers = active_markers

        # Convert to QPixmap
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        self._display_pixmap = QPixmap.fromImage(qimg)

    def _fade_touches(self):
        """Called by QTimer to animate marker fade-outs.

        Triggers a redraw if there are any active (non-expired) markers
        of any type (phone, PC, or mouse-pressed).
        """
        has_phone = bool(self._touch_markers)
        has_pc = bool(self._pc_markers)
        mouse_active = self._mouse_pressed
        if has_phone or has_pc or mouse_active:
            self._draw_overlay()
            self.update()

    @Slot(object)
    def on_touch_event(self, event: TouchEvent):
        """Handle phone touch event - coordinates are in phone screen space."""
        if event.event_type == EventType.TOUCH_UP:
            return

        self._touch_markers.append({
            "x": event.x,
            "y": event.y,
            "time": time.time(),
            "color": (0, 0, 255)  # Red for phone touches
        })
        if len(self._touch_markers) > 50:
            self._touch_markers = self._touch_markers[-50:]

        # Immediately update so the tap is visible
        self._draw_overlay()
        self.update()

    def _get_display_transform(self) -> tuple:
        """Calculate the current display transform (scale, offset).
        
        Returns (scale, offset_x, offset_y) for converting between
        widget coordinates and pixmap coordinates.
        """
        if self._display_pixmap is None or self._display_pixmap.isNull():
            return None

        widget_w = self.width()
        widget_h = self.height()
        pixmap_w = self._display_pixmap.width()
        pixmap_h = self._display_pixmap.height()

        if pixmap_w == 0 or pixmap_h == 0:
            return None

        scale = min(widget_w / pixmap_w, widget_h / pixmap_h)
        new_w = pixmap_w * scale
        new_h = pixmap_h * scale
        ox = (widget_w - new_w) / 2.0
        oy = (widget_h - new_h) / 2.0

        return (scale, ox, oy)

    def paintEvent(self, event):
        painter = QPainter(self)
        if self._display_pixmap:
            widget_w = self.width()
            widget_h = self.height()
            pixmap_w = self._display_pixmap.width()
            pixmap_h = self._display_pixmap.height()

            if pixmap_w > 0 and pixmap_h > 0:
                scale = min(widget_w / pixmap_w, widget_h / pixmap_h)
                new_w = int(pixmap_w * scale)
                new_h = int(pixmap_h * scale)
                x = (widget_w - new_w) // 2
                y = (widget_h - new_h) // 2
                painter.drawPixmap(x, y, new_w, new_h, self._display_pixmap)
                self._display_scale = scale
                self._display_offset = (x, y)
        else:
            painter.fillRect(self.rect(), QColor(0, 0, 0))
            painter.setPen(QPen(QColor(255, 255, 255)))
            painter.drawText(self.rect(), Qt.AlignCenter, "Waiting for video...")

    def _widget_to_phone(self, pos: QPoint) -> Optional[tuple]:
        """Convert widget coordinates to Android input coordinates."""
        transform = self._get_display_transform()
        if transform is None:
            return None
        scale, ox, oy = transform

        local_x = (pos.x() - ox) / scale
        local_y = (pos.y() - oy) / scale

        if self._display_pixmap is None or self._display_pixmap.isNull():
            return None

        pixmap_w = self._display_pixmap.width()
        pixmap_h = self._display_pixmap.height()

        if local_x < 0 or local_y < 0 or local_x > pixmap_w or local_y > pixmap_h:
            return None

        phone_w, phone_h = self._phone_size
        phone_x = local_x * phone_w / pixmap_w
        phone_y = local_y * phone_h / pixmap_h
        phone_x = max(0.0, min(float(phone_w - 1), phone_x))
        phone_y = max(0.0, min(float(phone_h - 1), phone_y))

        return (phone_x, phone_y)


    def _widget_to_video(self, pos: QPoint) -> Optional[tuple]:
        """Convert widget coordinates to video frame coordinates."""
        result = self._widget_to_phone(pos)
        if result is None:
            return None
        px, py = result
        vx = px * self._video_size[0] / self._phone_size[0]
        vy = py * self._video_size[1] / self._phone_size[1]
        return (vx, vy)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            self._mouse_pressed = True
            self._mouse_start_pos = event.pos()
            self._mouse_last_pos = event.pos()
            self._is_dragging = False
            self._drag_start_phone_pos = self._widget_to_phone(event.pos())

    def mouseMoveEvent(self, event: QMouseEvent):
        # Update debug position
        phone_pos = self._widget_to_phone(event.pos())
        if phone_pos:
            self._debug_phone_pos = phone_pos
            if not self._mouse_pressed:
                self.update()  # Redraw to show crosshair

        if self._mouse_pressed:
            self._mouse_last_pos = event.pos()
            if self._mouse_start_pos:
                dist = (event.pos() - self._mouse_start_pos).manhattanLength()
                if dist > self._drag_threshold and not self._is_dragging:
                    self._is_dragging = True

            if self._is_dragging:
                phone_pos = self._widget_to_phone(event.pos())
                if phone_pos:
                    self.pc_drag.emit(phone_pos[0], phone_pos[1])
                    self.update()

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and self._mouse_pressed:
            phone_end = self._widget_to_phone(event.pos())

            if self._is_dragging and self._drag_start_phone_pos and phone_end:
                duration = min(1000, max(100, int(
                    (event.pos() - self._mouse_start_pos).manhattanLength() * 2
                )))
                self.pc_swipe.emit(
                    self._drag_start_phone_pos[0], self._drag_start_phone_pos[1],
                    phone_end[0], phone_end[1],
                    duration
                )
                # Create persistent swipe marker
                self._pc_markers.append({
                    "type": "swipe",
                    "x1": self._drag_start_phone_pos[0],
                    "y1": self._drag_start_phone_pos[1],
                    "x2": phone_end[0],
                    "y2": phone_end[1],
                    "time": time.time(),
                    "color": (0, 255, 0)
                })

            elif phone_end and not self._is_dragging:
                self.pc_tap.emit(phone_end[0], phone_end[1])
                # Create persistent tap marker
                self._pc_markers.append({
                    "type": "tap",
                    "x": phone_end[0],
                    "y": phone_end[1],
                    "time": time.time(),
                    "color": (0, 255, 0)
                })

            # Limit markers to prevent memory leak
            if len(self._pc_markers) > 100:
                self._pc_markers = self._pc_markers[-100:]

            self._mouse_pressed = False
            self._mouse_start_pos = None
            self._mouse_last_pos = None
            self._is_dragging = False
            self._drag_start_phone_pos = None

        # Always redraw after release to show the persistent markers
        self._draw_overlay()
        self.update()
