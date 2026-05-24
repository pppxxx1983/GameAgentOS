"""
Log touch events to JSON file with timestamps.
"""
import json
import os
import time
from datetime import datetime
from typing import List, Optional

from utils.touch_parser import TouchEvent


class EventLogger:
    """Record touch events and save as JSON."""

    def __init__(self, output_dir: str = "recordings"):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)
        self.events: List[dict] = []
        self._start_time: Optional[float] = None
        self._recording = False
        self.current_file: Optional[str] = None
        self._display_size = (1080, 1920)
        self._first_touch_down_time: Optional[float] = None
        self._last_touch_up_time: Optional[float] = None

    def start(self, name: Optional[str] = None, display_size: tuple = (1080, 1920), start_time: Optional[float] = None):
        self.events = []
        self._start_time = start_time if start_time is not None else time.time()
        self._recording = True
        self.display_size = display_size
        self._first_touch_down_time = None
        self._last_touch_up_time = None
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if name:
            self.current_file = os.path.join(self.output_dir, f"{name}_{timestamp}.json")
        else:
            self.current_file = os.path.join(self.output_dir, f"events_{timestamp}.json")

    def log(self, event: TouchEvent):
        if not self._recording or self._start_time is None:
            return
        relative_time = time.time() - self._start_time
        entry = {
            "time": round(relative_time, 4),
            "type": event.event_type.value,
            "x": round(event.x, 2),
            "y": round(event.y, 2),
            "finger_id": event.finger_id,
            "device": event.device
        }
        self.events.append(entry)

        # Track first touch down and last touch up
        if event.event_type.value == "touch_down":
            if self._first_touch_down_time is None:
                self._first_touch_down_time = relative_time
        elif event.event_type.value == "touch_up":
            self._last_touch_up_time = relative_time

    def log_pc_input(self, event_type: str, x: float, y: float, extra: dict = None):
        """Log PC-side input events (tap, swipe, etc.)."""
        if not self._recording or self._start_time is None:
            return
        relative_time = time.time() - self._start_time
        entry = {
            "time": round(relative_time, 4),
            "type": event_type,
            "x": round(x, 2),
            "y": round(y, 2),
            "source": "pc"
        }
        if extra:
            entry.update(extra)
        self.events.append(entry)

    def stop(self):
        self._recording = False
        if self.current_file and self.events:
            data = {
                "recorded_at": datetime.now().isoformat(),
                "recording_start_time": datetime.fromtimestamp(self._start_time).isoformat() if self._start_time else None,
                "first_touch_down_time": round(self._first_touch_down_time, 4) if self._first_touch_down_time is not None else None,
                "last_touch_up_time": round(self._last_touch_up_time, 4) if self._last_touch_up_time is not None else None,
                "duration": round(time.time() - self._start_time, 2) if self._start_time else 0,
                "event_count": len(self.events),
                "display_width": self.display_size[0],
                "display_height": self.display_size[1],
                "events": self.events
            }
            with open(self.current_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        return self.current_file

    def load(self, filepath: str) -> dict:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
