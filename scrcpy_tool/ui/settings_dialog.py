"""
Settings dialog for configuring ADB path, scrcpy params, and recording options.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLineEdit, QSpinBox, QDoubleSpinBox, QCheckBox,
    QPushButton, QFileDialog, QLabel, QMessageBox, QGroupBox
)

from core.settings import AppSettings


class SettingsDialog(QDialog):
    """Modal dialog to edit and save AppSettings."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(450)
        self._settings = AppSettings.load()
        self._init_ui()
        self._load_values()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        # ── ADB ──
        adb_group = QGroupBox("ADB")
        adb_layout = QFormLayout(adb_group)
        adb_layout.setRowWrapPolicy(QFormLayout.DontWrapRows)

        adb_path_layout = QHBoxLayout()
        self._edit_adb_path = QLineEdit()
        self._edit_adb_path.setPlaceholderText("adb")
        adb_path_layout.addWidget(self._edit_adb_path)
        self._btn_browse_adb = QPushButton("Browse...")
        self._btn_browse_adb.clicked.connect(self._browse_adb)
        adb_path_layout.addWidget(self._btn_browse_adb)
        adb_layout.addRow("ADB executable:", adb_path_layout)

        layout.addWidget(adb_group)

        # ── Scrcpy Stream ──
        stream_group = QGroupBox("Scrcpy Stream")
        stream_layout = QFormLayout(stream_group)

        self._spin_bitrate = QSpinBox()
        self._spin_bitrate.setRange(1_000_000, 50_000_000)
        self._spin_bitrate.setSingleStep(1_000_000)
        stream_layout.addRow("Bitrate (bps):", self._spin_bitrate)

        self._spin_fps = QSpinBox()
        self._spin_fps.setRange(1, 120)
        stream_layout.addRow("Max FPS:", self._spin_fps)

        self._spin_max_width = QSpinBox()
        self._spin_max_width.setRange(0, 4096)
        self._spin_max_width.setSpecialValueText("No limit")
        stream_layout.addRow("Max width (px):", self._spin_max_width)

        layout.addWidget(stream_group)

        # ── Recording ──
        record_group = QGroupBox("Recording")
        record_layout = QFormLayout(record_group)

        out_layout = QHBoxLayout()
        self._edit_output_dir = QLineEdit()
        out_layout.addWidget(self._edit_output_dir)
        self._btn_browse_out = QPushButton("Browse...")
        self._btn_browse_out.clicked.connect(self._browse_output)
        out_layout.addWidget(self._btn_browse_out)
        record_layout.addRow("Output directory:", out_layout)

        self._spin_record_fps = QDoubleSpinBox()
        self._spin_record_fps.setRange(1.0, 120.0)
        self._spin_record_fps.setDecimals(1)
        self._spin_record_fps.setSingleStep(5.0)
        record_layout.addRow("Record FPS:", self._spin_record_fps)

        layout.addWidget(record_group)

        # ── Behavior ──
        behavior_group = QGroupBox("Behavior")
        behavior_layout = QFormLayout(behavior_group)

        self._chk_auto_connect = QCheckBox("Auto-connect first available device")
        behavior_layout.addRow(self._chk_auto_connect)

        self._spin_touch_duration = QDoubleSpinBox()
        self._spin_touch_duration.setRange(0.1, 5.0)
        self._spin_touch_duration.setDecimals(1)
        self._spin_touch_duration.setSingleStep(0.1)
        behavior_layout.addRow("Touch marker duration (s):", self._spin_touch_duration)

        layout.addWidget(behavior_group)

        # ── Buttons ──
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        self._btn_save = QPushButton("Save")
        self._btn_save.setDefault(True)
        self._btn_save.clicked.connect(self._save)
        self._btn_cancel = QPushButton("Cancel")
        self._btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self._btn_save)
        btn_layout.addWidget(self._btn_cancel)
        layout.addLayout(btn_layout)

    def _load_values(self):
        s = self._settings
        self._edit_adb_path.setText(s.adb_path)
        self._spin_bitrate.setValue(s.scrcpy_bitrate)
        self._spin_fps.setValue(s.scrcpy_max_fps)
        self._spin_max_width.setValue(s.scrcpy_max_width)
        self._edit_output_dir.setText(s.output_dir)
        self._spin_record_fps.setValue(s.record_fps)
        self._chk_auto_connect.setChecked(s.auto_connect)
        self._spin_touch_duration.setValue(s.touch_display_duration)

    def _browse_adb(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select ADB executable", "", "Executable (adb adb.exe);;All Files (*)"
        )
        if path:
            self._edit_adb_path.setText(path)

    def _browse_output(self):
        path = QFileDialog.getExistingDirectory(
            self, "Select Output Directory", self._edit_output_dir.text()
        )
        if path:
            self._edit_output_dir.setText(path)

    def _save(self):
        self._settings.adb_path = self._edit_adb_path.text().strip() or "adb"
        self._settings.scrcpy_bitrate = self._spin_bitrate.value()
        self._settings.scrcpy_max_fps = self._spin_fps.value()
        self._settings.scrcpy_max_width = self._spin_max_width.value()
        self._settings.output_dir = self._edit_output_dir.text().strip() or "recordings"
        self._settings.record_fps = self._spin_record_fps.value()
        self._settings.auto_connect = self._chk_auto_connect.isChecked()
        self._settings.touch_display_duration = self._spin_touch_duration.value()
        self._settings.save()
        self.accept()

    @staticmethod
    def open(parent=None) -> bool:
        """Convenience static method. Returns True if saved."""
        dlg = SettingsDialog(parent)
        return dlg.exec() == QDialog.Accepted
