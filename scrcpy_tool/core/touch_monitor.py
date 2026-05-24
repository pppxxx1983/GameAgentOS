"""
Monitor touch events from Android device via adb getevent.
"""
import subprocess
import threading
import time
from typing import Callable, List, Optional

from PySide6.QtCore import QObject, Signal

from utils.touch_parser import TouchParser, TouchEvent, TouchDevice


class TouchMonitor(QObject, threading.Thread):
    """Monitor phone touch events and emit parsed TouchEvents."""

    touch_event = Signal(TouchEvent)
    error_occurred = Signal(str)
    stopped = Signal()

    def __init__(self, serial: str, touch_devices: List[TouchDevice], display_width: int = 1080, display_height: int = 1920):
        QObject.__init__(self)
        threading.Thread.__init__(self, daemon=True)
        self.serial = serial
        self.touch_devices = touch_devices
        self._running = False
        self._process: Optional[subprocess.Popen] = None
        self.parser = TouchParser(display_width=display_width, display_height=display_height)
        # Feed device info so raw coordinates can be mapped to screen space
        self.parser._devices = {d.path: d for d in touch_devices}
        if touch_devices:
            self.parser.default_device = touch_devices[0].path

    def run(self):
        self._running = True
        if not self.touch_devices:
            self.error_occurred.emit("No touch devices found")
            self.stopped.emit()
            return

        # Monitor the first touch device (same as scrcpy-game)
        device_path = self.touch_devices[0].path
        cmd = ["adb", "-s", self.serial, "shell", "getevent", "-lt", device_path]

        start_time = None

        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1
            )

            for line in self._process.stdout:
                if not self._running:
                    break
                line = line.strip()
                if not line:
                    continue

                if start_time is None:
                    try:
                        start_time = float(line.strip().split('[')[1].split(']')[0])
                    except Exception:
                        start_time = time.time()

                event = self.parser.parse_line(line, start_time)
                if event:
                    self.touch_event.emit(event)


        except Exception as e:
            self.error_occurred.emit(str(e))
        finally:
            self._cleanup()
            self.stopped.emit()

    def _cleanup(self):
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=1)
            except Exception:
                pass
            self._process = None

    def stop(self):
        self._running = False
        if self._process and self._process.stdout:
            try:
                self._process.stdout.close()
            except Exception:
                pass
        self._cleanup()
