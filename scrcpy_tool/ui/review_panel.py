"""
Review Panel

右侧 dock panel，展示 pending 的 stable-segment review packet，
支持人工标注、complete、reject。
"""

from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QTextEdit, QGroupBox, QMessageBox,
    QSizePolicy, QFileDialog
)
from PySide6.QtGui import QPixmap, QImage

from image_manager import ImageManager
from config.project import ProjectPaths


class ReviewPanel(QWidget):
    """人工审核 stable-segment review packet 的面板。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image_manager: Optional[ImageManager] = None
        self._current_packet = None
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # ===== 标题 =====
        self._lbl_title = QLabel("Review Packet")
        self._lbl_title.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(self._lbl_title)

        # ===== 图片展示区 =====
        self._img_label = QLabel("No packet pending")
        self._img_label.setAlignment(Qt.AlignCenter)
        self._img_label.setStyleSheet("background-color: #2a2a2a; color: #aaa; font-size: 13px;")
        self._img_label.setMinimumSize(200, 300)
        self._img_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self._img_label, stretch=1)

        # ===== Packet 信息 =====
        info_group = QGroupBox("Segment Info")
        info_layout = QVBoxLayout(info_group)

        self._lbl_packet_id = QLabel("Packet: —")
        self._lbl_segment_id = QLabel("Segment: —")
        self._lbl_duration = QLabel("Duration: —")
        self._lbl_device = QLabel("Device: —")
        self._lbl_resolution = QLabel("Resolution: —")

        for lbl in (self._lbl_packet_id, self._lbl_segment_id, self._lbl_duration,
                    self._lbl_device, self._lbl_resolution):
            lbl.setStyleSheet("font-size: 11px; color: #444;")
            info_layout.addWidget(lbl)

        layout.addWidget(info_group)

        # ===== 标注输入 =====
        annotate_group = QGroupBox("Annotation")
        annotate_layout = QVBoxLayout(annotate_group)

        # Family
        family_row = QHBoxLayout()
        family_row.addWidget(QLabel("Family:"))
        self._cmb_family = QComboBox()
        self._cmb_family.addItems([
            "unknown", "login", "lobby_or_map", "battle",
            "menu_or_page", "popup_or_dialog", "loading"
        ])
        self._cmb_family.setCurrentText("unknown")
        family_row.addWidget(self._cmb_family, stretch=1)
        annotate_layout.addLayout(family_row)

        # Scene Label
        label_row = QHBoxLayout()
        label_row.addWidget(QLabel("Label:"))
        self._txt_label = QLineEdit()
        self._txt_label.setPlaceholderText("e.g. 主城地图")
        label_row.addWidget(self._txt_label, stretch=1)
        annotate_layout.addLayout(label_row)

        # Notes / VLM Summary
        annotate_layout.addWidget(QLabel("Notes:"))
        self._txt_notes = QTextEdit()
        self._txt_notes.setPlaceholderText("Optional notes or VLM summary...")
        self._txt_notes.setMaximumHeight(80)
        annotate_layout.addWidget(self._txt_notes)

        layout.addWidget(annotate_group)

        # ===== 操作按钮 =====
        btn_row = QHBoxLayout()

        self._btn_complete = QPushButton("Complete")
        self._btn_complete.setStyleSheet(
            "QPushButton { background-color: #4CAF50; color: white; font-weight: bold; }"
        )
        self._btn_complete.clicked.connect(self._on_complete)

        self._btn_reject = QPushButton("Reject")
        self._btn_reject.setStyleSheet(
            "QPushButton { background-color: #f44336; color: white; }"
        )
        self._btn_reject.clicked.connect(self._on_reject)

        self._btn_refresh = QPushButton("Refresh")
        self._btn_refresh.clicked.connect(self._refresh)

        btn_row.addWidget(self._btn_complete)
        btn_row.addWidget(self._btn_reject)
        btn_row.addWidget(self._btn_refresh)
        layout.addLayout(btn_row)

        # ===== 状态提示 =====
        self._lbl_status = QLabel("Waiting for connection...")
        self._lbl_status.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(self._lbl_status)

        layout.addStretch()

        self._set_ui_enabled(False)

    # ------------------------------------------------------------------ #
    #  Public
    # ------------------------------------------------------------------ #

    def set_image_manager(self, image_manager: Optional[ImageManager]):
        """连接成功后传入 ImageManager，开始加载 pending packet。"""
        self._image_manager = image_manager
        self._refresh()

    def clear(self):
        """断开连接后清空状态。"""
        self._image_manager = None
        self._current_packet = None
        self._clear_ui()
        self._lbl_status.setText("Disconnected")

    # ------------------------------------------------------------------ #
    #  Internal
    # ------------------------------------------------------------------ #

    def _refresh(self):
        """重新加载当前 pending packet。"""
        if self._image_manager is None:
            self._clear_ui()
            self._lbl_status.setText("Waiting for connection...")
            return

        packet = self._image_manager.get_open_review_packet()
        if packet is None:
            self._clear_ui()
            pending = self._image_manager.list_review_packets("pending")
            self._lbl_status.setText(f"No open packet. {len(pending)} pending in queue.")
            return

        self._load_packet(packet)

    def _load_packet(self, packet):
        """把 packet 数据渲染到 UI。"""
        self._current_packet = packet
        self._set_ui_enabled(True)

        # 加载图片（representative_image 是相对 packets_dir 的路径）
        img_path = ProjectPaths.review_packets_dir() / packet.representative_image
        self._load_image(img_path)

        # 信息
        seg = packet.segment
        self._lbl_packet_id.setText(f"Packet: {packet.packet_id}")
        self._lbl_segment_id.setText(f"Segment: {packet.segment_id}")
        self._lbl_duration.setText(f"Duration: {seg.get('duration_frames', '?')} frames")

        # extra_meta 被 Segment.to_dict() 展平到顶层
        self._lbl_device.setText(f"Device: {seg.get('device', '—')}")
        res = f"{seg.get('display_width', '?')}x{seg.get('display_height', '?')}"
        self._lbl_resolution.setText(f"Resolution: {res}")

        self._lbl_status.setText(f"Status: {packet.status}")

    def _load_image(self, img_path: Path):
        """用 OpenCV 读取后转为 QPixmap 显示。"""
        if not img_path.exists():
            self._img_label.setText("Image not found")
            return

        # cv2.imread can fail on Windows when the path contains non-ASCII
        # characters. Read bytes through numpy first, then decode with OpenCV.
        data = np.fromfile(str(img_path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            self._img_label.setText("Failed to load image")
            return

        # BGR -> RGB
        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w, ch = img_rgb.shape
        bytes_per_line = ch * w
        qt_image = QImage(img_rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qt_image)

        # 缩放到标签大小，保持比例
        scaled = pixmap.scaled(
            self._img_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self._img_label.setPixmap(scaled)

    def _clear_ui(self):
        """清空展示状态。"""
        self._current_packet = None
        self._img_label.clear()
        self._img_label.setText("No packet pending")

        self._lbl_packet_id.setText("Packet: —")
        self._lbl_segment_id.setText("Segment: —")
        self._lbl_duration.setText("Duration: —")
        self._lbl_device.setText("Device: —")
        self._lbl_resolution.setText("Resolution: —")

        self._txt_label.clear()
        self._txt_notes.clear()
        self._cmb_family.setCurrentText("unknown")
        self._set_ui_enabled(False)

    def _set_ui_enabled(self, enabled: bool):
        self._btn_complete.setEnabled(enabled)
        self._btn_reject.setEnabled(enabled)
        self._txt_label.setEnabled(enabled)
        self._txt_notes.setEnabled(enabled)
        self._cmb_family.setEnabled(enabled)

    # ------------------------------------------------------------------ #
    #  Actions
    # ------------------------------------------------------------------ #

    def _on_complete(self):
        if self._image_manager is None or self._current_packet is None:
            return

        label = self._txt_label.text().strip()
        family = self._cmb_family.currentText()
        notes = self._txt_notes.toPlainText().strip()

        if not label:
            QMessageBox.warning(self, "Missing Label", "Please enter a scene label before completing.")
            return

        result = {
            "label": label,
            "family": family,
            "notes": notes,
        }

        try:
            self._image_manager.complete_review_packet(
                self._current_packet.packet_id,
                reviewer="human",
                result=result,
            )
            self._lbl_status.setText(f"Completed: {self._current_packet.packet_id}")
            self._refresh()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to complete packet: {e}")

    def _on_reject(self):
        if self._image_manager is None or self._current_packet is None:
            return

        reason = self._txt_notes.toPlainText().strip()
        if not reason:
            reason = "Rejected by reviewer"

        try:
            self._image_manager.reject_review_packet(
                self._current_packet.packet_id,
                reviewer="human",
                reason=reason,
            )
            self._lbl_status.setText(f"Rejected: {self._current_packet.packet_id}")
            self._refresh()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to reject packet: {e}")

    # ------------------------------------------------------------------ #
    #  Resize: keep image scaled
    # ------------------------------------------------------------------ #

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._current_packet is not None:
            img_path = ProjectPaths.review_packets_dir() / self._current_packet.representative_image
            self._load_image(img_path)
