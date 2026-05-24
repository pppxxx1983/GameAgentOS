"""
Low-latency video stream using the mature scrcpy-client library.

This wraps scrcpy.Client to keep the same interface as the old VideoStream,
so main_window.py needs zero changes beyond the import.
"""
import threading
import time
from typing import Optional

import numpy as np
import scrcpy
from PySide6.QtCore import QObject, Signal, QTimer


class ScrcpyStream(QObject):
    """Capture video frames via scrcpy-server and emit decoded frames."""

    frame_ready = Signal(np.ndarray)   # BGR image
    error_occurred = Signal(str)
    stopped = Signal()

    def __init__(
        self,
        serial: str,
        size: Optional[str] = None,
        bitrate: int = 8000000,
        max_fps: int = 60,
    ):
        super().__init__()
        self.serial = serial
        self.size = size                 # e.g. "720x1280"
        self.bitrate = bitrate
        self.max_fps = max_fps
        self.client: Optional[scrcpy.Client] = None
        self._running = False
        self._stop_requested = False

        # Frame buffer: decoder thread writes, Qt timer reads.
        # This decouples the decoder thread from Qt event loop pressure.
        self._pending_frame: Optional[np.ndarray] = None

        # Flush pending frame to the UI at ~60 Hz.
        self._flush_timer = QTimer(self)
        self._flush_timer.timeout.connect(self._flush_frame)
        self._flush_timer.start(16)

    # --------------------------------------------------------------------- #
    #  Qt-facing API
    # --------------------------------------------------------------------- #
    def start(self):
        """Launch scrcpy connection (non-blocking)."""
        self._running = True
        try:
            max_width = 0
            if self.size:
                try:
                    w, h = map(int, self.size.lower().split("x"))
                    max_width = max(w, h)
                except Exception:
                    pass

            self.client = scrcpy.Client(
                device=self.serial,
                max_width=max_width,
                bitrate=self.bitrate,
                max_fps=self.max_fps,
                block_frame=True,          # callback blocks decoder until it returns
            )

            def on_init():
                pass

            def on_frame(frame):
                # Fast path: just store a reference.
                # The QTimer on the main thread will pick it up.
                if frame is not None and self._running:
                    self._pending_frame = frame

            def on_disconnect():
                self._running = False
                self.stopped.emit()

            self.client.add_listener(scrcpy.EVENT_INIT, on_init)
            self.client.add_listener(scrcpy.EVENT_FRAME, on_frame)
            self.client.add_listener(scrcpy.EVENT_DISCONNECT, on_disconnect)
            self.client.start(daemon_threaded=True)
        except Exception as e:
            self.error_occurred.emit(str(e))
            self._running = False
            self.stopped.emit()

    def stop(self):
        """Gracefully stop scrcpy connection (non-blocking)."""
        self._stop_requested = True
        self._running = False
        self._flush_timer.stop()
        self._pending_frame = None

        client = self.client
        self.client = None

        if client:
            # Run the potentially-blocking client.stop() in a background thread
            # with a timeout to prevent hanging.
            def _do_stop():
                try:
                    stop_thread = threading.Thread(target=client.stop, daemon=True)
                    stop_thread.start()
                    stop_thread.join(timeout=3.0)
                except Exception:
                    pass

            threading.Thread(target=_do_stop, daemon=True).start()

        self.stopped.emit()

    # --------------------------------------------------------------------- #
    #  Internals
    # --------------------------------------------------------------------- #
    def _flush_frame(self):
        """Called by QTimer on the main thread."""
        if self._stop_requested:
            return
        if self._pending_frame is not None and self._running:
            self.frame_ready.emit(self._pending_frame)
            self._pending_frame = None
