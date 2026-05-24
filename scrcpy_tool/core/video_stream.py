"""
Video stream capture from Android device using adb screenrecord.
Outputs raw H.264 stream which is decoded via PyAV.
"""
import subprocess
import threading
import time
from typing import Optional

import numpy as np
import av
from PySide6.QtCore import QObject, Signal


class ADBH264Stream:
    """File-like wrapper for adb screenrecord stdout."""

    def __init__(self, process: subprocess.Popen):
        self._process = process
        self._closed = False

    def read(self, size: int = -1) -> bytes:
        if self._closed or self._process.poll() is not None:
            return b""
        try:
            return self._process.stdout.read(size)
        except Exception:
            return b""

    def close(self):
        self._closed = True


class VideoStream(QObject, threading.Thread):
    """Capture H.264 stream from adb screenrecord and emit decoded frames."""

    frame_ready = Signal(np.ndarray)  # BGR image
    error_occurred = Signal(str)
    stopped = Signal()

    # screenrecord max duration is 180 seconds, we restart before that
    RESTART_INTERVAL = 170  # seconds

    def __init__(self, serial: str, size: Optional[str] = None, bitrate: int = 8000000):
        QObject.__init__(self)
        threading.Thread.__init__(self, daemon=True)
        self.serial = serial
        self.size = size  # e.g. "720x1280"
        self.bitrate = bitrate
        self._running = False
        self._process: Optional[subprocess.Popen] = None

    def run(self):
        self._running = True
        last_restart = time.time()

        try:
            while self._running:
                if time.time() - last_restart > self.RESTART_INTERVAL:
                    self._cleanup_process()
                    last_restart = time.time()

                self._start_process()
                if not self._process:
                    time.sleep(0.5)
                    continue

                stream = ADBH264Stream(self._process)
                try:
                    # Open H.264 elementary stream
                    # NOTE: do NOT use fflags=nobuffer - it breaks H.264 probing
                    container = av.open(stream, format="h264")
                    video_stream = container.streams.video[0]
                    video_stream.thread_type = "AUTO"

                    for packet in container.demux(video_stream):
                        if not self._running:
                            break
                        if packet is None:
                            continue
                        for frame in packet.decode():
                            if not self._running:
                                break
                            # Convert to numpy BGR
                            img = frame.to_ndarray(format="bgr24")
                            self.frame_ready.emit(img)

                except av.FFmpegError as e:
                    if self._running:
                        self.error_occurred.emit(f"Decode error: {e}")
                except Exception as e:
                    if self._running:
                        self.error_occurred.emit(f"Stream error: {e}")
                finally:
                    try:
                        stream.close()
                    except Exception:
                        pass

                if self._running:
                    time.sleep(0.3)

        except Exception as e:
            self.error_occurred.emit(str(e))
        finally:
            self._cleanup()
            self.stopped.emit()

    def _start_process(self):
        cmd = [
            "adb", "-s", self.serial,
            "exec-out", "screenrecord",
            "--output-format=h264",
            f"--bit-rate={self.bitrate}",
        ]
        if self.size:
            cmd.extend([f"--size={self.size}"])
        cmd.append("-")

        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0
            )
        except Exception as e:
            self.error_occurred.emit(f"Failed to start screenrecord: {e}")
            self._process = None

    def _cleanup_process(self):
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=2)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
            self._process = None

    def _cleanup(self):
        self._cleanup_process()

    def stop(self):
        self._running = False
        if self._process and self._process.stdout:
            try:
                self._process.stdout.close()
            except Exception:
                pass
        self._cleanup()
