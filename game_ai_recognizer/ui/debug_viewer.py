"""
Game AI Recognizer - PySide6 本地调试界面
支持：打开图片 / 打开视频选帧 / 分析 / 显示画框图 + 区域列表 + 详情
"""
import json
import os
import sys
from pathlib import Path
from typing import Optional

# 支持直接运行 ui/debug_viewer.py（确保能找到 core / detectors 等包）
_project_root = Path(__file__).parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

import cv2
from PIL import Image
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGraphicsEllipseItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
    QHBoxLayout,
)

COLOR_MAP = {
    "button": QColor("#00CC00"),
    "input": QColor("#0066CC"),
    "icon": QColor("#CC00CC"),
    "close": QColor("#CC0000"),
    "back": QColor("#CC8800"),
    "menu": QColor("#00AAAA"),
    "default": QColor("#888888"),
}
HIGHLIGHT_COLOR = QColor("#FF0000")


def pil_to_pixmap(pil_img: Image.Image) -> QPixmap:
    """PIL Image -> QPixmap"""
    if pil_img.mode == "RGBA":
        fmt = QImage.Format_ARGB32
        data = pil_img.tobytes("raw", "BGRA")
    else:
        pil_img = pil_img.convert("RGB")
        fmt = QImage.Format_RGB888
        data = pil_img.tobytes()
    w, h = pil_img.size
    bytes_per_line = w * (4 if fmt == QImage.Format_ARGB32 else 3)
    qimg = QImage(data, w, h, bytes_per_line, fmt)
    return QPixmap.fromImage(qimg)


def cv_bgr_to_pixmap(frame) -> QPixmap:
    """OpenCV BGR ndarray -> QPixmap"""
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg)


class AnalysisWorker(QThread):
    """后台分析线程：运行 analyze_image，通过信号返回结果"""

    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, image_path: str):
        super().__init__()
        self.image_path = image_path

    def run(self):
        try:
            from core.analyzer import analyze_image
            result = analyze_image(self.image_path)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class RegionGraphicsItem:
    """封装一个可点击区域的图形项集合（框+中心点+标签）"""

    def __init__(self, scene, clickable, font):
        self.scene = scene
        self.data = clickable
        self.items = []

        x, y, w, h = clickable["bbox"]
        cx, cy = clickable.get("center", [x + w // 2, y + h // 2])
        color = COLOR_MAP.get(clickable.get("type", "button"), COLOR_MAP["default"])

        self.rect = QGraphicsRectItem(x, y, w, h)
        pen = QPen(color, 2)
        self.rect.setPen(pen)
        self.rect.setBrush(QBrush(Qt.NoBrush))
        scene.addItem(self.rect)
        self.items.append(self.rect)

        self.ellipse = QGraphicsEllipseItem(cx - 4, cy - 4, 8, 8)
        self.ellipse.setPen(QPen(Qt.NoPen))
        self.ellipse.setBrush(QBrush(color))
        scene.addItem(self.ellipse)
        self.items.append(self.ellipse)

        self.text = QGraphicsTextItem(clickable.get("id", ""))
        self.text.setFont(font)
        self.text.setDefaultTextColor(color)
        self.text.setPos(x, max(y - 18, 0))
        scene.addItem(self.text)
        self.items.append(self.text)

        self._normal_pen = pen
        self._normal_brush = QBrush(color)
        self._highlight_pen = QPen(HIGHLIGHT_COLOR, 4)
        self._highlight_brush = QBrush(HIGHLIGHT_COLOR)

    def set_highlight(self, highlighted):
        if highlighted:
            self.rect.setPen(self._highlight_pen)
            self.ellipse.setBrush(self._highlight_brush)
            self.text.setDefaultTextColor(HIGHLIGHT_COLOR)
        else:
            self.rect.setPen(self._normal_pen)
            self.ellipse.setBrush(self._normal_brush)
            self.text.setDefaultTextColor(self._normal_pen.color())

    def remove(self):
        for item in self.items:
            self.scene.removeItem(item)


class DebugViewer(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Game AI Recognizer - 调试查看器")
        self.resize(1400, 950)

        self.image_path: Optional[str] = None
        self.raw_image: Optional[Image.Image] = None
        self.result: Optional[dict] = None
        self.clickables: list = []
        self.region_items: list = []

        # 视频相关
        self.video_cap = None
        self.video_timer = QTimer(self)
        self.video_timer.timeout.connect(self._next_video_frame)
        self.total_frames = 0
        self.current_frame_idx = 0
        self.is_playing = False
        self.current_frame_bgr = None
        self._was_playing = False

        self.label_font = QFont("Microsoft YaHei", 9)

        self._build_toolbar()
        self._build_central()

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_toolbar(self):
        toolbar = QToolBar()
        self.addToolBar(toolbar)

        btn_open = QPushButton("打开图片")
        btn_open.setFixedWidth(90)
        btn_open.clicked.connect(self._open_image)
        toolbar.addWidget(btn_open)

        btn_open_video = QPushButton("打开视频")
        btn_open_video.setFixedWidth(90)
        btn_open_video.clicked.connect(self._open_video)
        toolbar.addWidget(btn_open_video)

        self.btn_analyze = QPushButton("分析")
        self.btn_analyze.setFixedWidth(90)
        self.btn_analyze.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        self.btn_analyze.clicked.connect(self._analyze)
        toolbar.addWidget(self.btn_analyze)

        toolbar.addSeparator()

        self.info_label = QLabel("场景: -  |  状态: -  |  区域: 0")
        self.info_label.setStyleSheet("color: #555; font-size: 13px;")
        toolbar.addWidget(self.info_label)

    def _build_central(self):
        splitter = QSplitter(Qt.Horizontal)
        self.setCentralWidget(splitter)

        # 左侧：图形视图 + 视频控制条
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.view = QGraphicsView()
        self.view.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.view.setBackgroundBrush(QBrush(QColor("#2b2b2b")))
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        left_layout.addWidget(self.view)

        self.scene = QGraphicsScene()
        self.view.setScene(self.scene)

        # 视频控制条（默认隐藏）
        self.video_controls = QWidget()
        vc_layout = QHBoxLayout(self.video_controls)
        vc_layout.setContentsMargins(5, 2, 5, 2)

        self.btn_play = QPushButton("播放")
        self.btn_play.setFixedWidth(70)
        self.btn_play.clicked.connect(self._play_pause_video)
        vc_layout.addWidget(self.btn_play)

        self.slider_frame = QSlider(Qt.Horizontal)
        self.slider_frame.setRange(0, 0)
        self.slider_frame.valueChanged.connect(self._on_slider_changed)
        self.slider_frame.sliderPressed.connect(self._on_slider_pressed)
        vc_layout.addWidget(self.slider_frame, stretch=1)

        self.lbl_frame_info = QLabel("帧 0 / 0")
        self.lbl_frame_info.setFixedWidth(140)
        vc_layout.addWidget(self.lbl_frame_info)

        self.btn_analyze_frame = QPushButton("分析当前帧")
        self.btn_analyze_frame.setFixedWidth(110)
        self.btn_analyze_frame.setStyleSheet("background-color: #2196F3; color: white;")
        self.btn_analyze_frame.clicked.connect(self._analyze_current_frame)
        vc_layout.addWidget(self.btn_analyze_frame)

        self.video_controls.hide()
        left_layout.addWidget(self.video_controls)

        splitter.addWidget(left_widget)

        # 右侧：列表 + 详情
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(10, 10, 10, 10)

        lbl_list = QLabel("可点击区域")
        lbl_list.setStyleSheet("font-weight: bold; font-size: 14px;")
        right_layout.addWidget(lbl_list)

        self.list_widget = QListWidget()
        self.list_widget.setFont(QFont("Consolas", 10))
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        right_layout.addWidget(self.list_widget, stretch=2)

        lbl_detail = QLabel("区域详情")
        lbl_detail.setStyleSheet("font-weight: bold; font-size: 14px;")
        right_layout.addWidget(lbl_detail)

        self.detail_edit = QTextEdit()
        self.detail_edit.setFont(QFont("Consolas", 10))
        self.detail_edit.setReadOnly(True)
        self.detail_edit.setStyleSheet("background-color: #f5f5f5; color: #222222;")
        right_layout.addWidget(self.detail_edit, stretch=1)

        splitter.addWidget(right_widget)
        splitter.setSizes([1000, 400])

        self.statusBar().showMessage("就绪")

    # ------------------------------------------------------------------
    # 图片模式
    # ------------------------------------------------------------------

    def load_image(self, path: str):
        self._close_video()
        self.image_path = path
        self.raw_image = Image.open(path).convert("RGB")
        self._show_image_on_scene(self.raw_image)
        self._clear_regions()
        self.statusBar().showMessage(f"已打开: {os.path.basename(path)}")

    def load_result(self, image_path: str, result: dict):
        self._close_video()
        self.image_path = image_path
        self.raw_image = Image.open(image_path).convert("RGB")
        self.result = result
        self.clickables = result.get("clickables", [])
        self._show_image_on_scene(self.raw_image)
        self._render_regions()
        self._refresh_info()
        self.statusBar().showMessage(f"已加载结果: {len(self.clickables)} 个区域")

    def _open_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择游戏截图", "", "图片文件 (*.png *.jpg *.jpeg *.bmp);;所有文件 (*)"
        )
        if path:
            self.load_image(path)

    def _analyze(self):
        if not self.image_path:
            QMessageBox.warning(self, "提示", "请先打开一张图片或视频")
            return
        self._do_analyze(self.image_path)

    def _do_analyze(self, image_path: str):
        self._set_analyzing(True)
        self.statusBar().showMessage("正在分析，请稍候...")

        self.worker = AnalysisWorker(image_path)
        self.worker.finished.connect(self._on_analysis_finished)
        self.worker.error.connect(self._on_analysis_error)
        self.worker.start()

    def _set_analyzing(self, analyzing: bool):
        """分析期间禁用/恢复相关按钮"""
        self.btn_analyze.setEnabled(not analyzing)
        self.btn_analyze_frame.setEnabled(not analyzing)

    def _on_analysis_finished(self, result: dict):
        self._set_analyzing(False)
        self.result = result
        self.clickables = result.get("clickables", [])
        self._render_regions()
        self._refresh_info()
        self.statusBar().showMessage(f"分析完成 | 找到 {len(self.clickables)} 个区域")

    def _on_analysis_error(self, error_msg: str):
        self._set_analyzing(False)
        QMessageBox.critical(self, "分析失败", error_msg)
        self.statusBar().showMessage("分析失败")

    # ------------------------------------------------------------------
    # 视频模式
    # ------------------------------------------------------------------

    def _open_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择视频文件", "", "视频文件 (*.mp4 *.avi *.mov *.mkv);;所有文件 (*)"
        )
        if not path:
            return

        self._close_video()
        self.video_cap = cv2.VideoCapture(path)
        if not self.video_cap.isOpened():
            QMessageBox.critical(self, "错误", "无法打开视频文件")
            return

        self.total_frames = int(self.video_cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.current_frame_idx = 0
        self.is_playing = False

        self.slider_frame.setRange(0, max(self.total_frames - 1, 0))
        self.slider_frame.setValue(0)
        self.video_controls.show()

        self._seek_frame(0)
        self.statusBar().showMessage(
            f"已打开视频: {os.path.basename(path)} | 共 {self.total_frames} 帧"
        )

    def _close_video(self):
        if self.video_cap:
            self.video_cap.release()
            self.video_cap = None
        self.video_timer.stop()
        self.is_playing = False
        self.btn_play.setText("播放")
        self.video_controls.hide()
        self.current_frame_bgr = None

    def _seek_frame(self, frame_idx: int):
        if not self.video_cap:
            return
        frame_idx = max(0, min(frame_idx, self.total_frames - 1))
        self.video_cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = self.video_cap.read()
        if ret:
            self.current_frame_idx = frame_idx
            self.current_frame_bgr = frame
            self._show_video_frame(frame)
            self.slider_frame.blockSignals(True)
            self.slider_frame.setValue(frame_idx)
            self.slider_frame.blockSignals(False)
            self._update_frame_label()

    def _show_video_frame(self, frame):
        pixmap = cv_bgr_to_pixmap(frame)
        self.scene.clear()
        self.region_items.clear()
        self.pixmap_item = QGraphicsPixmapItem(pixmap)
        self.scene.addItem(self.pixmap_item)
        self.scene.setSceneRect(self.pixmap_item.boundingRect())
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

    def _next_video_frame(self):
        if not self.video_cap or not self.is_playing:
            return
        ret, frame = self.video_cap.read()
        if ret:
            self.current_frame_idx += 1
            self.current_frame_bgr = frame
            self._show_video_frame(frame)
            self.slider_frame.blockSignals(True)
            self.slider_frame.setValue(self.current_frame_idx)
            self.slider_frame.blockSignals(False)
            self._update_frame_label()
        else:
            self.is_playing = False
            self.video_timer.stop()
            self.btn_play.setText("播放")

    def _play_pause_video(self):
        if not self.video_cap:
            return
        if self.is_playing:
            self.is_playing = False
            self.video_timer.stop()
            self.btn_play.setText("播放")
        else:
            if self.current_frame_idx >= self.total_frames - 1:
                self._seek_frame(0)
            self.is_playing = True
            self.video_timer.start(33)
            self.btn_play.setText("暂停")

    def _on_slider_pressed(self):
        self._was_playing = self.is_playing
        if self.is_playing:
            self._play_pause_video()

    def _on_slider_changed(self, value):
        if not self.video_cap:
            return
        self._seek_frame(value)

    def _update_frame_label(self):
        fps = self.video_cap.get(cv2.CAP_PROP_FPS) if self.video_cap else 30
        sec = self.current_frame_idx / fps if fps > 0 else 0
        self.lbl_frame_info.setText(f"帧 {self.current_frame_idx}/{self.total_frames} | {sec:.1f}s")

    def _analyze_current_frame(self):
        if self.current_frame_bgr is None:
            QMessageBox.warning(self, "提示", "没有可分析的帧，请先打开视频并拖动到目标帧")
            return

        os.makedirs("storage/temp", exist_ok=True)
        temp_path = f"storage/temp/frame_{self.current_frame_idx:06d}.png"
        ok = cv2.imwrite(temp_path, self.current_frame_bgr)
        if not ok:
            QMessageBox.critical(self, "保存失败", f"无法将当前帧保存到:\n{temp_path}")
            return

        self.image_path = temp_path
        self.statusBar().showMessage(f"正在分析第 {self.current_frame_idx} 帧...")
        self._do_analyze(temp_path)

    # ------------------------------------------------------------------
    # 绘图与通用
    # ------------------------------------------------------------------

    def _show_image_on_scene(self, pil_img: Image.Image):
        self.scene.clear()
        self.region_items.clear()
        pixmap = pil_to_pixmap(pil_img)
        self.pixmap_item = QGraphicsPixmapItem(pixmap)
        self.scene.addItem(self.pixmap_item)
        self.scene.setSceneRect(self.pixmap_item.boundingRect())
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

    def _render_regions(self):
        for item in self.region_items:
            item.remove()
        self.region_items.clear()
        self.list_widget.clear()

        for i, c in enumerate(self.clickables):
            rg = RegionGraphicsItem(self.scene, c, self.label_font)
            self.region_items.append(rg)
            name = c.get("name", "") or "UI元素"
            t = c.get("type", "")
            conf = c.get("confidence", 0)
            self.list_widget.addItem(f"{c['id']}: {name} ({t}) [{conf:.2f}]")

    def _clear_regions(self):
        for item in self.region_items:
            item.remove()
        self.region_items.clear()
        self.clickables.clear()
        self.result = None
        self.list_widget.clear()
        self.detail_edit.clear()
        self.info_label.setText("场景: -  |  状态: -  |  区域: 0")

    def _refresh_info(self):
        if not self.result:
            return
        scene = self.result.get("scene", "unknown")
        state = self.result.get("state", "unknown")
        n = len(self.clickables)
        self.info_label.setText(f"场景: {scene}  |  状态: {state}  |  区域: {n}")

    def _on_row_changed(self, row: int):
        if row < 0 or row >= len(self.clickables):
            return
        for i, rg in enumerate(self.region_items):
            rg.set_highlight(i == row)
        c = self.clickables[row]
        self.detail_edit.setPlainText(json.dumps(c, ensure_ascii=False, indent=2))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "pixmap_item") and self.pixmap_item:
            self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)


def launch_viewer(image_path: str = None, result: dict = None):
    app = QApplication.instance()
    created = False
    if app is None:
        app = QApplication(sys.argv)
        created = True

    window = DebugViewer()
    if image_path and result:
        window.load_result(image_path, result)
    window.show()

    if created:
        app.exec()


if __name__ == "__main__":
    launch_viewer()
