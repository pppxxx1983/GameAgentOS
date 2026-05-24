"""
Main window integrating all components.
"""
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import Qt, Slot, Signal
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QComboBox, QPushButton, QLabel, QMessageBox,
    QStatusBar, QGroupBox, QSplitter, QApplication,
    QFileDialog, QInputDialog, QMenuBar, QMenu,
    QDockWidget
)
from PySide6.QtGui import QAction

from core.adb_manager import ADBManager, Device
from core.scrcpy_stream import ScrcpyStream
from core.touch_monitor import TouchMonitor
from core.input_controller import InputController
from core.event_logger import EventLogger
from core.recorder import VideoRecorder
from core.settings import AppSettings
from config.project import ProjectPaths, ProjectManager
from image_manager import ImageManager
from utils.touch_parser import TouchParser
from vision import SegmentDetector

from ui.video_widget import VideoWidget
from ui.replay_widget import ReplayWidget
from ui.settings_dialog import SettingsDialog
from ui.review_panel import ReviewPanel


class MainWindow(QMainWindow):
    # Internal signal to marshal device changes from ADB thread to main thread
    _device_changed_signal = Signal(list)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Android Screen Recorder & Controller")
        self.setMinimumSize(1000, 800)

        # Project management
        self._project_info: Optional[dict] = None
        self._recent_projects: list = []

        # Settings (will be reloaded after project is opened)
        self._settings = AppSettings.load()

        # Core components
        self._adb = ADBManager(interval=2.0, adb_path=self._settings.adb_path)
        self._adb.add_listener(self._on_devices_changed_proxy)
        self._device_changed_signal.connect(self._on_devices_changed, Qt.QueuedConnection)

        self._video_stream: Optional[ScrcpyStream] = None
        self._touch_monitor: Optional[TouchMonitor] = None
        self._input_controller: Optional[InputController] = None
        self._event_logger = EventLogger(output_dir=self._settings.get_output_dir())
        self._video_recorder = VideoRecorder(
            output_dir=self._settings.get_output_dir(),
            fps=self._settings.record_fps
        )
        self._image_manager: Optional[ImageManager] = None
        self._segment_detector: Optional[SegmentDetector] = None
        self._review_packet_blocked = False
        self._review_panel: Optional[ReviewPanel] = None
        self._prev_phase: Optional[str] = None
        self._review_frame_counter: int = 0
        self._stable_run_ids: list[str] = []
        self._stable_run_packet_created = False

        self._current_device: Optional[str] = None
        self._display_size: tuple = (1080, 1920)
        self._touch_devices: list = []
        self._connected = False
        self._recording = False
        self._recording_start_time: Optional[float] = None
        self._closing = False  # Flag to prevent re-entrant cleanup

        # Connect to QApplication.aboutToQuit for last-resort thread cleanup
        app = QApplication.instance()
        if app:
            app.aboutToQuit.connect(self._on_about_to_quit)

        self._init_menu()
        self._init_ui()
        self._init_review_panel()
        self._adb.start()
        self._check_project_on_startup()

    def _init_menu(self):
        """Initialize menu bar with project management."""
        menubar = QMenuBar(self)
        self.setMenuBar(menubar)

        # File menu
        file_menu = menubar.addMenu("File")

        self._act_new_project = QAction("New Project...", self)
        self._act_new_project.setShortcut("Ctrl+N")
        self._act_new_project.triggered.connect(self._new_project)
        file_menu.addAction(self._act_new_project)

        self._act_open_project = QAction("Open Project...", self)
        self._act_open_project.setShortcut("Ctrl+O")
        self._act_open_project.triggered.connect(self._open_project)
        file_menu.addAction(self._act_open_project)

        file_menu.addSeparator()

        # Recent projects submenu
        self._menu_recent = QMenu("Recent Projects", self)
        file_menu.addMenu(self._menu_recent)
        self._refresh_recent_menu()

        file_menu.addSeparator()

        self._act_project_info = QAction("Project Info", self)
        self._act_project_info.triggered.connect(self._show_project_info)
        file_menu.addAction(self._act_project_info)

    def _check_project_on_startup(self):
        """Check if a project is already open; if not, prompt user."""
        # Try to load recent project
        recent = ProjectManager.list_recent_projects()
        if recent and ProjectPaths.is_valid_project(recent[0]):
            self._load_project(recent[0])
        else:
            # No recent project, show prompt
            reply = QMessageBox.question(
                self, "Open Project",
                "No project is currently open.\n\nDo you want to create a new project or open an existing one?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Yes
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._new_project()
            elif reply == QMessageBox.StandardButton.No:
                self._open_project()
            # Cancel: continue with default (code directory)

    def _new_project(self):
        """Create a new project."""
        dir_path = QFileDialog.getExistingDirectory(
            self, "Select Parent Directory for New Project",
            str(Path.home()),
            QFileDialog.Option.ShowDirsOnly
        )
        if not dir_path:
            return

        name, ok = QInputDialog.getText(
            self, "Project Name", "Enter project name:"
        )
        if not ok or not name:
            return

        project_path = Path(dir_path) / name
        game_name, ok = QInputDialog.getText(
            self, "Game Name", "Enter game name:",
            text="MyGame"
        )
        if not ok:
            game_name = "MyGame"

        try:
            info = ProjectManager.create_project(
                str(project_path),
                game_name=game_name
            )
            self._load_project(str(project_path))
            QMessageBox.information(
                self, "Project Created",
                f"Project '{info['name']}' created successfully.\n\n"
                f"Location: {project_path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to create project:\n{e}")

    def _open_project(self):
        """Open an existing project."""
        dir_path = QFileDialog.getExistingDirectory(
            self, "Open Project",
            str(Path.home()),
            QFileDialog.Option.ShowDirsOnly
        )
        if not dir_path:
            return

        if not ProjectPaths.is_valid_project(dir_path):
            reply = QMessageBox.question(
                self, "Not a Project",
                "The selected directory is not a valid project.\n"
                "Do you want to initialize it as a new project?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._new_project()
            return

        self._load_project(dir_path)

    def _load_project(self, path: str):
        """Load a project and update UI."""
        try:
            info = ProjectManager.open_project(path)
            ProjectManager.add_to_recent(path)
            self._project_info = info
            self._recent_projects = ProjectManager.list_recent_projects()

            # Reload settings from new project
            self._settings = AppSettings.load()

            # Update recorder output directory
            self._video_recorder = VideoRecorder(
                output_dir=self._settings.get_output_dir(),
                fps=self._settings.record_fps
            )
            self._event_logger = EventLogger(
                output_dir=self._settings.get_output_dir()
            )

            self._update_project_display()
            self._refresh_recent_menu()

            self._status.showMessage(
                f"Project: {info.get('name', 'Unknown')} | "
                f"Game: {info.get('game_name', 'Unknown')}"
            )
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to open project:\n{e}")

    def _refresh_recent_menu(self):
        """Update the recent projects submenu."""
        self._menu_recent.clear()
        recent = ProjectManager.list_recent_projects()

        if not recent:
            act = QAction("(No recent projects)", self)
            act.setEnabled(False)
            self._menu_recent.addAction(act)
            return

        for path in recent:
            name = Path(path).name
            act = QAction(name, self)
            act.setStatusTip(path)
            act.triggered.connect(lambda checked, p=path: self._load_project(p))
            self._menu_recent.addAction(act)

        self._menu_recent.addSeparator()
        act_clear = QAction("Clear History", self)
        act_clear.triggered.connect(self._clear_recent)
        self._menu_recent.addAction(act_clear)

    def _clear_recent(self):
        """Clear recent projects history."""
        history_file = Path(__file__).parent.parent / ".projects_history.json"
        if history_file.exists():
            history_file.unlink()
        self._refresh_recent_menu()

    def _show_project_info(self):
        """Show current project information dialog."""
        info = self._project_info
        if not info:
            QMessageBox.information(self, "Project Info", "No project is currently open.")
            return

        text = (
            f"<b>Project Name:</b> {info.get('name', 'Unknown')}<br>"
            f"<b>Game Name:</b> {info.get('game_name', 'Unknown')}<br>"
            f"<b>Location:</b> {ProjectPaths.root()}<br>"
            f"<b>Created:</b> {info.get('created_at', 'Unknown')}<br>"
            f"<b>Version:</b> {info.get('version', '1.0.0')}<br><br>"
            f"<b>Paths:</b><br>"
            f"  Recordings: {ProjectPaths.recordings_dir()}<br>"
            f"  Templates: {ProjectPaths.game_templates_dir()}<br>"
            f"  Recognition: {ProjectPaths.recognition_dir()}<br>"
            f"  Settings: {ProjectPaths.settings_file()}"
        )
        QMessageBox.information(self, "Project Info", text)

    def _update_project_display(self):
        """Update window title and any project-related UI."""
        if self._project_info:
            name = self._project_info.get('name', 'Unknown')
            game = self._project_info.get('game_name', 'Unknown')
            self.setWindowTitle(f"Android Screen Recorder - [{name}] ({game})")
            self._lbl_project.setText(f"[{name}]")
            self._lbl_project.setToolTip(f"Project: {name}\nGame: {game}\nPath: {ProjectPaths.root()}")
            self._lbl_project.setStyleSheet("color: #2e7d32; font-size: 11px; font-weight: bold;")
        else:
            self.setWindowTitle("Android Screen Recorder & Controller")
            self._lbl_project.setText("[No Project]")
            self._lbl_project.setToolTip("Current project. Use File menu to open/create.")
            self._lbl_project.setStyleSheet("color: #666; font-size: 11px;")

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setSpacing(8)
        layout.setContentsMargins(10, 10, 10, 10)

        # ===== Top control bar =====
        top_bar = QHBoxLayout()

        # Project info label
        self._lbl_project = QLabel("[No Project]")
        self._lbl_project.setStyleSheet("color: #666; font-size: 11px;")
        self._lbl_project.setToolTip("Current project. Use File menu to open/create.")
        top_bar.addWidget(self._lbl_project)
        top_bar.addSpacing(15)

        # Device selector
        self._device_combo = QComboBox()
        self._device_combo.setMinimumWidth(250)
        self._device_combo.setPlaceholderText("Select device...")
        top_bar.addWidget(QLabel("Device:"))
        top_bar.addWidget(self._device_combo)

        self._btn_connect = QPushButton("Connect")
        self._btn_connect.setCheckable(True)
        self._btn_connect.clicked.connect(self._toggle_connect)
        top_bar.addWidget(self._btn_connect)

        self._btn_refresh = QPushButton("Refresh")
        self._btn_refresh.clicked.connect(self._manual_refresh)
        top_bar.addWidget(self._btn_refresh)

        top_bar.addStretch()

        # Recording controls
        self._btn_record = QPushButton("Start Recording")
        self._btn_record.setCheckable(True)
        self._btn_record.setEnabled(False)
        self._btn_record.clicked.connect(self._toggle_record)
        top_bar.addWidget(self._btn_record)

        self._btn_replay = QPushButton("Replay")
        self._btn_replay.clicked.connect(self._open_replay)
        top_bar.addWidget(self._btn_replay)

        top_bar.addSpacing(20)
        self._btn_settings = QPushButton("Settings")
        self._btn_settings.clicked.connect(self._open_settings)
        top_bar.addWidget(self._btn_settings)

        layout.addLayout(top_bar)

        # ===== Status bar =====
        self._status = QStatusBar()
        self.setStatusBar(self._status)
        self._status.showMessage("Ready - No device connected")

        # ===== Main content =====
        splitter = QSplitter(Qt.Horizontal)

        # Video widget
        self._video_widget = VideoWidget()
        self._video_widget._touch_display_duration = self._settings.touch_display_duration
        self._video_widget.pc_tap.connect(self._on_pc_tap)
        self._video_widget.pc_swipe.connect(self._on_pc_swipe)
        splitter.addWidget(self._video_widget)

        # Side panel
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(5, 5, 5, 5)

        # Quick actions
        actions = QGroupBox("Quick Actions")
        al = QVBoxLayout(actions)
        self._btn_home = QPushButton("Home")
        self._btn_home.clicked.connect(lambda: self._send_key("home"))
        self._btn_back = QPushButton("Back")
        self._btn_back.clicked.connect(lambda: self._send_key("back"))
        self._btn_recent = QPushButton("Recent Apps")
        self._btn_recent.clicked.connect(lambda: self._send_key("recent"))
        self._btn_power = QPushButton("Power")
        self._btn_power.clicked.connect(lambda: self._send_key("power"))

        for btn in (self._btn_home, self._btn_back, self._btn_recent, self._btn_power):
            btn.setEnabled(False)
            al.addWidget(btn)
        al.addStretch()
        side_layout.addWidget(actions)

        # Recording info
        info = QGroupBox("Recording Info")
        il = QVBoxLayout(info)
        self._lbl_record_info = QLabel("Not recording")
        self._lbl_record_info.setWordWrap(True)
        il.addWidget(self._lbl_record_info)
        il.addStretch()
        side_layout.addWidget(info)

        side_layout.addStretch()
        splitter.addWidget(side)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        layout.addWidget(splitter, stretch=1)

    def _init_review_panel(self):
        """Create the review panel as a right-side dock widget."""
        self._review_panel = ReviewPanel(self)
        dock = QDockWidget("Review", self)
        dock.setWidget(self._review_panel)
        dock.setAllowedAreas(Qt.RightDockWidgetArea | Qt.LeftDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

    # ===== ADB Device Management =====

    def _on_devices_changed_proxy(self, devices):
        """Called from ADB background thread - just marshal to main thread."""
        self._device_changed_signal.emit(devices)

    @Slot(list)
    def _on_devices_changed(self, devices):
        if self._closing:
            return
        current_text = self._device_combo.currentText()
        self._device_combo.clear()

        available = [d for d in devices if d.status == "device"]
        for d in available:
            label = f"{d.serial}"
            if d.model:
                label += f" ({d.model})"
            self._device_combo.addItem(label, d.serial)

        # Restore selection if still available
        if current_text:
            for i in range(self._device_combo.count()):
                if self._device_combo.itemText(i) == current_text:
                    self._device_combo.setCurrentIndex(i)
                    break
        else:
            # Auto-select first device if nothing was previously selected
            if self._device_combo.count() > 0:
                self._device_combo.setCurrentIndex(0)

        if not available and self._connected and not self._closing:
            self._disconnect()
            QMessageBox.warning(self, "Device Disconnected", "The connected device was lost.")

    def _manual_refresh(self):
        devices = self._adb.get_devices()
        self._on_devices_changed(devices)

    def _get_selected_serial(self):
        idx = self._device_combo.currentIndex()
        if idx >= 0:
            return self._device_combo.itemData(idx)
        return None

    # ===== Connect / Disconnect =====

    def _toggle_connect(self):
        if self._btn_connect.isChecked():
            serial = self._get_selected_serial()
            if not serial:
                QMessageBox.warning(self, "No Device", "Please select a device first.")
                self._btn_connect.setChecked(False)
                return
            self._connect(serial)
        else:
            self._disconnect()

    def _connect(self, serial: str):
        self._current_device = serial
        self._status.showMessage(f"Connecting to {serial}...")

        # Get display size
        size = self._adb.get_display_size(serial)
        if size:
            self._display_size = size
            self._video_widget.set_phone_size(size[0], size[1])
            self._video_widget.set_video_size(size[0], size[1])
            print(f"[Connect] Display size: {size[0]}x{size[1]}")

        # Get touch devices
        touch_info = self._adb.get_touch_devices(serial)
        parser = TouchParser(
            display_width=self._display_size[0],
            display_height=self._display_size[1]
        )
        self._touch_devices = parser.parse_device_info(touch_info)

        # Start video stream (scrcpy low-latency path)
        self._video_stream = ScrcpyStream(
            serial,
            bitrate=self._settings.scrcpy_bitrate,
            max_fps=self._settings.scrcpy_max_fps,
        )
        self._video_stream.frame_ready.connect(self._on_frame)
        self._video_stream.error_occurred.connect(self._on_stream_error)
        self._video_stream.stopped.connect(self._on_stream_stopped)
        self._video_stream.start()

        # Start touch monitor
        if self._touch_devices:
            self._touch_monitor = TouchMonitor(
                serial,
                self._touch_devices,
                display_width=self._display_size[0],
                display_height=self._display_size[1],
            )
            self._touch_monitor.touch_event.connect(
                self._on_touch_event, type=Qt.QueuedConnection
            )
            self._touch_monitor.start()

        # Input controller
        self._input_controller = InputController(serial, self._video_stream.client)

        # Stable-segment review packet generation starts with the connection.
        self._image_manager = ImageManager(ProjectPaths.root())
        self._segment_detector = SegmentDetector(use_weighted_diff=False)
        self._prev_phase = None
        self._review_frame_counter = 0
        self._stable_run_ids = []
        self._stable_run_packet_created = False
        self._review_packet_blocked = self._image_manager.has_open_review_packet()
        if self._review_packet_blocked:
            packet = self._image_manager.get_open_review_packet()
            print(f"[ReviewPacket] Existing open packet blocks new packets: {packet.packet_id if packet else 'unknown'}")
        else:
            print("[ReviewPacket] Auto packet generation enabled")

        if self._review_panel:
            self._review_panel.set_image_manager(self._image_manager)

        self._connected = True
        self._btn_connect.setText("Disconnect")
        self._btn_record.setEnabled(True)
        for btn in (self._btn_home, self._btn_back, self._btn_recent, self._btn_power):
            btn.setEnabled(True)

        self._status.showMessage(
            f"Connected to {serial} | Display: "
            f"{self._display_size[0]}x{self._display_size[1]}"
        )

    def _disconnect(self):
        if self._closing:
            return

        self._stop_recording()

        # Stop touch monitor first
        if self._touch_monitor:
            self._touch_monitor.stop()
            self._touch_monitor = None

        # Stop video stream
        if self._video_stream:
            self._video_stream.stop()
            self._video_stream = None

        self._input_controller = None
        self._image_manager = None
        self._segment_detector = None
        self._review_packet_blocked = False
        self._prev_phase = None
        self._review_frame_counter = 0
        self._stable_run_ids = []
        self._stable_run_packet_created = False
        if self._review_panel:
            self._review_panel.clear()
        self._connected = False
        self._current_device = None

        self._btn_connect.setChecked(False)
        self._btn_connect.setText("Connect")
        self._btn_record.setEnabled(False)
        for btn in (self._btn_home, self._btn_back, self._btn_recent, self._btn_power):
            btn.setEnabled(False)

        self._status.showMessage("Disconnected")

    # ===== Frame & Touch Handling =====

    @Slot(np.ndarray)
    def _on_frame(self, frame: np.ndarray):
        if not self._connected or self._closing:
            return

        # Record if active
        if self._recording:
            if not self._video_recorder.is_recording():
                h, w = frame.shape[:2]
                self._video_recorder.start(
                    (w, h), name=self._current_device or "record",
                    start_time=self._recording_start_time
                )
            self._video_recorder.write(frame)

        self._process_review_packet_frame(frame)

        self._video_widget.update_frame(frame)

    def _process_review_packet_frame(self, frame: np.ndarray):
        """Feed frames into the stable-segment packet pipeline."""
        if self._image_manager is None or self._segment_detector is None:
            return

        try:
            frame_id = self._image_manager.add_frame(frame, source="realtime")
            fb = self._image_manager.get_frame_buffer()
            self._review_frame_counter += 1
            phase = self._segment_detector.detect_current_phase(fb)

            # Log every phase transition immediately so short spikes are visible
            if self._prev_phase is not None and self._prev_phase != phase:
                print(f"[ReviewPacket] Phase transition: {self._prev_phase} -> {phase}")

            # Periodic diagnostic (every 30 frames)
            if self._review_frame_counter % 30 == 0:
                open_packet = self._image_manager.get_open_review_packet()
                print(
                    f"[ReviewPacket] total_frames={self._review_frame_counter}, "
                    f"buffer_frames={fb.get_frame_count()}, phase={phase}, "
                    f"stable_run={len(self._stable_run_ids)}/{self._segment_detector.min_stable_frames}, "
                    f"created_for_run={self._stable_run_packet_created}, "
                    f"open_packet={open_packet.packet_id if open_packet else 'none'}"
                )

            if self._image_manager.has_open_review_packet():
                if not self._review_packet_blocked:
                    packet = self._image_manager.get_open_review_packet()
                    print(f"[ReviewPacket] Packet open; waiting for completion: {packet.packet_id if packet else 'unknown'}")
                    self._review_packet_blocked = True
                    if self._review_panel:
                        self._review_panel.set_image_manager(self._image_manager)
                self._prev_phase = phase
                return

            if self._review_packet_blocked:
                print("[ReviewPacket] Queue unblocked; watching for next stable segment")
                self._review_packet_blocked = False

            segment = None
            if phase == SegmentDetector.PHASE_STABLE:
                self._stable_run_ids.append(frame_id)
                max_run = max(self._segment_detector.min_stable_frames * 2, 12)
                self._stable_run_ids = self._stable_run_ids[-max_run:]
                if (
                    not self._stable_run_packet_created
                    and len(self._stable_run_ids) >= self._segment_detector.min_stable_frames
                ):
                    print(f"[ReviewPacket] Stable threshold reached: {len(self._stable_run_ids)} frames")
                    segment = self._segment_detector.build_segment_from_frame_ids(
                        fb,
                        self._stable_run_ids[-self._segment_detector.min_stable_frames:],
                    )
                    if segment is not None:
                        print(f"[ReviewPacket] Stable run ready: {segment.segment_id}, "
                              f"duration={segment.duration_frames}, avg_diff={segment.avg_diff:.4f}")
                    else:
                        print("[ReviewPacket] Stable run segment build returned None")
            else:
                self._stable_run_ids = []
                self._stable_run_packet_created = False

            if (
                segment is None
                and self._prev_phase == SegmentDetector.PHASE_STABLE
                and phase in (SegmentDetector.PHASE_CHANGING, SegmentDetector.PHASE_TRANSITION)
            ):
                segment = self._segment_detector.detect(fb)
                if segment is not None:
                    print(f"[ReviewPacket] Stable segment closed: {segment.segment_id}, "
                          f"duration={segment.duration_frames}, avg_diff={segment.avg_diff:.4f}")

            self._prev_phase = phase

            if segment is None:
                return

            packet = self._image_manager.create_review_packet_from_segment(
                segment,
                source="stable_segment",
                extra_meta={
                    "device": self._current_device,
                    "display_width": self._display_size[0],
                    "display_height": self._display_size[1],
                },
            )
            if packet is not None:
                self._review_packet_blocked = True
                self._stable_run_packet_created = True
                print(f"[ReviewPacket] Created {packet.packet_id} from {segment.segment_id}")
                self._status.showMessage(f"Review packet created: {packet.packet_id}")
                if self._review_panel:
                    self._review_panel.set_image_manager(self._image_manager)
            else:
                self._stable_run_packet_created = False
                print("[ReviewPacket] create_review_packet_from_segment returned None (another packet may be open)")
        except Exception as e:
            print(f"[ReviewPacket] ERROR: {e}")

    @Slot(object)
    def _on_touch_event(self, event):
        if self._closing:
            return
        if self._recording:
            # Use host wall-clock time relative to recording start so that
            # events stay perfectly in sync with the video timeline.
            self._event_logger.log(event)
            rel_t = time.time() - self._recording_start_time
            if event.event_type.value == "touch_down":
                print(f"[Touch] DOWN  screen=({event.x:.1f}, {event.y:.1f})  time={rel_t:.3f}s")
            elif event.event_type.value == "touch_up":
                print(f"[Touch] UP    screen=({event.x:.1f}, {event.y:.1f})  time={rel_t:.3f}s")
        self._video_widget.on_touch_event(event)

    @Slot(str)
    def _on_stream_error(self, msg: str):
        if self._closing:
            return
        self._status.showMessage(f"Error: {msg}")

    @Slot()
    def _on_stream_stopped(self):
        """Handle unexpected stream disconnection."""
        if self._closing:
            return
        if self._connected:
            self._disconnect()
            if not self._closing:
                QMessageBox.warning(
                    self, "Stream Disconnected", "The video stream was lost."
                )

    # ===== PC Input Forwarding =====

    def _on_pc_tap(self, x: float, y: float):
        print(f"[PC Tap] Sending to Android: ({int(x)}, {int(y)})")
        if self._input_controller:
            self._input_controller.tap(x, y)
            if self._recording:
                self._event_logger.log_pc_input("tap", x, y)
                t = time.time() - self._recording_start_time
                print(f"[PC]    TAP   screen=({x:.1f}, {y:.1f})  time={t:.3f}s")

    def _on_pc_swipe(self, x1, y1, x2, y2, duration):
        if self._input_controller:
            self._input_controller.swipe(x1, y1, x2, y2, duration)
            if self._recording:
                self._event_logger.log_pc_input(
                    "swipe", x1, y1, {"x2": x2, "y2": y2, "duration": duration}
                )
                t = time.time() - self._recording_start_time
                print(f"[PC]    SWIPE screen=({x1:.1f}, {y1:.1f})->({x2:.1f}, {y2:.1f})  time={t:.3f}s")

    def _send_key(self, action: str):
        if not self._input_controller:
            return
        method = getattr(self._input_controller, action, None)
        if method:
            method()
            if self._recording:
                self._event_logger.log_pc_input(action, 0, 0)

    # ===== Recording =====

    def _toggle_record(self):
        if self._btn_record.isChecked():
            self._start_recording()
        else:
            self._stop_recording()

    def _start_recording(self):
        if not self._connected:
            return
        self._recording = True
        self._recording_start_time = time.time()
        self._event_logger.start(
            name=self._current_device,
            display_size=self._display_size,
            start_time=self._recording_start_time
        )
        print(f"[Recording] Started at {datetime.fromtimestamp(self._recording_start_time).strftime('%Y-%m-%d %H:%M:%S')}")
        self._btn_record.setText("Stop Recording")
        self._lbl_record_info.setText("Recording...")
        self._status.showMessage(f"Recording started | {self._current_device}")

    def _stop_recording(self):
        if not self._recording:
            return
        self._recording = False
        video_file = self._video_recorder.stop()
        event_file = self._event_logger.stop()
        self._btn_record.setChecked(False)
        self._btn_record.setText("Start Recording")

        info = []
        if video_file:
            info.append(f"Video: {os.path.basename(video_file)}")
        if event_file:
            info.append(f"Events: {os.path.basename(event_file)}")
        self._lbl_record_info.setText(
            "\n".join(info) if info else "Not recording"
        )
        self._status.showMessage("Recording stopped")

    # ===== Replay =====

    def _open_replay(self):
        # Open as a truly independent window (no parent) so it survives
        # even if the user clicks back to the main window.
        self._replay_window = ReplayWidget()
        self._replay_window.show()

    def _open_settings(self):
        if SettingsDialog.open(self):
            # Reload settings
            self._settings = AppSettings.load()
            # Apply ADB path change
            # (ADBManager uses the path at scan time; we can't hot-swap easily,
            #  but next restart will pick it up. For immediate effect we can
            #  recreate ADBManager or just document it.)
            self._video_widget._touch_display_duration = self._settings.touch_display_duration
            self._status.showMessage("Settings saved. Some changes require reconnect.")

    # ===== Cleanup =====

    def closeEvent(self, event):
        """Safely clean up all resources when the window closes."""
        self._closing = True

        self._status.showMessage("Shutting down...")

        # Disconnect from device (stops streams, monitors, etc.)
        self._disconnect()

        # Stop ADB monitoring thread
        self._adb.stop()

        # Process pending events to flush any queued signals
        QApplication.processEvents()

        # Accept the close event so the window closes immediately
        event.accept()

    def _on_about_to_quit(self):
        """Last-resort cleanup when QApplication is about to quit.

        The scrcpy-client library may keep non-daemon threads running
        internally. If any remain when Python tries to exit, it hangs
        forever. This handler force-exits to prevent that.
        """
        for thread in threading.enumerate():
            if thread is not threading.main_thread() and not thread.daemon:
                os._exit(0)
                return
