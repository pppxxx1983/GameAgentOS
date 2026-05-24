"""
Android touch event parser for adb getevent output.
"""
import re
from dataclasses import dataclass, field
from typing import Optional, Dict, List
from enum import Enum


class EventType(Enum):
    TOUCH_DOWN = "down"
    TOUCH_MOVE = "move"
    TOUCH_UP = "up"
    UNKNOWN = "unknown"


@dataclass
class TouchEvent:
    timestamp: float  # seconds (relative to start)
    event_type: EventType
    x: float  # screen coordinate 0~display_width
    y: float  # screen coordinate 0~display_height
    finger_id: int = 0
    raw_x: int = 0
    raw_y: int = 0
    device: str = ""


@dataclass
class TouchDevice:
    path: str
    name: str
    min_x: int = 0
    max_x: int = 0
    min_y: int = 0
    max_y: int = 0
    width: int = 0
    height: int = 0
    has_mt: bool = False    # multi-touch ABS axes
    has_abs: bool = False   # absolute axes
    has_rel: bool = False   # relative axes (mouse/trackpad)


class TouchParser:
    """Parse `adb shell getevent -lt` output."""

    # Regex for getevent -lt output.
    # Supports both formats:
    #   [timestamp] /dev/input/event2: EV_ABS ABS_X 00000001   (with device path)
    #   [timestamp] EV_ABS ABS_X 00000001                       (without device path)
    EVENT_LINE_RE = re.compile(
        r'^\[\s*([\d\.]+)\]\s+(?:(\S+):\s+)?(\S+)\s+(\S+)\s+(.+)'
    )

    def __init__(self, display_width: int = 1080, display_height: int = 1920):
        self.display_width = display_width
        self.display_height = display_height
        self._devices: Dict[str, TouchDevice] = {}
        self._pending: Dict[str, dict] = {}  # device_path -> current event data
        self.default_device: Optional[str] = None

    def _commit_device(self, devices: list, current: TouchDevice):
        """Add current device to list if it has valid touch axes."""
        if not current:
            return
        if current.has_abs and current.max_x > current.min_x and current.max_y > current.min_y:
            current.width = current.max_x - current.min_x + 1
            current.height = current.max_y - current.min_y + 1
            devices.append(current)
        elif current.has_rel:
            # Relative device (mouse/trackpad) – no min/max range
            devices.append(current)

    def parse_device_info(self, text: str) -> List[TouchDevice]:
        """Parse output of `getevent -il/-lp` to find touch devices.

        Looks for devices with ABS_MT_POSITION_X/Y (or ABS_X/Y) axes,
        without requiring INPUT_PROP_DIRECT (many devices omit it).
        """
        devices = []
        current = None

        for line in text.splitlines():
            line = line.strip()
            if line.startswith("add device"):
                # Save previous device if valid
                self._commit_device(devices, current)
                m = re.search(r'add device \d+: (.+)', line)
                current = TouchDevice(path=m.group(1).strip(), name="") if m else None
            elif current is not None:
                if line.startswith("name:"):
                    current.name = line.split(":", 1)[1].strip().strip('"')
                elif ("0035" in line or "ABS_MT_POSITION_X" in line) and ("min" in line and "max" in line):
                    m = re.search(r'min[=:\s]+(-?\d+)[,;\s]*max[=:\s]+(-?\d+)', line)
                    if m:
                        current.min_x = int(m.group(1))
                        current.max_x = int(m.group(2))
                        current.has_mt = True
                        current.has_abs = True
                elif ("0036" in line or "ABS_MT_POSITION_Y" in line) and ("min" in line and "max" in line):
                    m = re.search(r'min[=:\s]+(-?\d+)[,;\s]*max[=:\s]+(-?\d+)', line)
                    if m:
                        current.min_y = int(m.group(1))
                        current.max_y = int(m.group(2))
                        current.has_abs = True
                elif ("0000" in line or "ABS_X" in line) and ("min" in line and "max" in line):
                    # Fallback single-touch axis
                    if current.max_x == 0:
                        m = re.search(r'min[=:\s]+(-?\d+)[,;\s]*max[=:\s]+(-?\d+)', line)
                        if m:
                            current.min_x = int(m.group(1))
                            current.max_x = int(m.group(2))
                            current.has_abs = True
                elif ("0001" in line or "ABS_Y" in line) and ("min" in line and "max" in line):
                    if current.max_y == 0:
                        m = re.search(r'min[=:\s]+(-?\d+)[,;\s]*max[=:\s]+(-?\d+)', line)
                        if m:
                            current.min_y = int(m.group(1))
                            current.max_y = int(m.group(2))
                            current.has_abs = True
                elif "REL_X" in line or ("0002" in line and "0000" in line and "min" not in line):
                    current.has_rel = True
                elif "REL_Y" in line or ("0002" in line and "0001" in line and "min" not in line):
                    current.has_rel = True

        # Commit last device
        self._commit_device(devices, current)

        # Priority: multi-touch ABS > single-touch ABS > REL fallback
        abs_mt = [d for d in devices if d.has_mt]
        abs_st = [d for d in devices if d.has_abs and not d.has_mt]
        rel = [d for d in devices if d.has_rel and not d.has_abs]
        preferred = abs_mt or abs_st or rel or devices

        self._devices = {d.path: d for d in preferred}
        self.default_device = preferred[0].path if preferred else None
        return preferred

    # Event code aliases: support both human-readable labels and raw hex codes
    _EV_ABS = {"EV_ABS", "0003"}
    _EV_SYN = {"EV_SYN", "0000"}
    _EV_KEY = {"EV_KEY", "0001"}
    _EV_REL = {"EV_REL", "0002"}
    _ABS_MT_TRACKING_ID = {"ABS_MT_TRACKING_ID", "0039"}
    _ABS_MT_POSITION_X = {"ABS_MT_POSITION_X", "0035"}
    _ABS_MT_POSITION_Y = {"ABS_MT_POSITION_Y", "0036"}
    _BTN_TOUCH = {"BTN_TOUCH", "014a"}
    _SYN_REPORT = {"SYN_REPORT", "0000"}
    _REL_X = {"REL_X", "0000"}
    _REL_Y = {"REL_Y", "0001"}

    @staticmethod
    def _parse_value(raw: str):
        """Parse getevent value: supports hex numbers and UP/DOWN text."""
        raw = raw.strip()
        if raw == "DOWN":
            return 1
        if raw == "UP":
            return 0
        try:
            return int(raw, 16)
        except ValueError:
            return None

    def parse_line(self, line: str, start_time: float) -> Optional[TouchEvent]:
        """Parse a single getevent line (supports both -l labels and raw hex codes)."""
        line = line.strip()
        if not line.startswith('['):
            return None

        m = self.EVENT_LINE_RE.match(line)
        if not m:
            return None

        timestamp = float(m.group(1))
        device = (m.group(2).strip() if m.group(2) else None) or self.default_device or "default"
        ev_type = m.group(3)
        ev_code = m.group(4)
        ev_value = self._parse_value(m.group(5))
        if ev_value is None:
            return None

        if device not in self._pending:
            self._pending[device] = {
                'tracking_id': -1,
                'x': -1,
                'y': -1,
                'has_data': False
            }

        pending = self._pending[device]
        result = None

        # Check whether this device is an ABS touchscreen (primary) or REL-only
        dev = self._devices.get(device)
        is_abs_device = dev and dev.has_abs

        if ev_type in self._EV_ABS:
            if ev_code in self._ABS_MT_TRACKING_ID:
                pending['tracking_id'] = ev_value
                if ev_value == -1 or ev_value == 0xffffffff:
                    # Touch up
                    if pending['has_data']:
                        result = self._make_event(
                            timestamp, device, pending, EventType.TOUCH_UP, start_time
                        )
                    pending['has_data'] = False
                    pending['abs_active'] = False
                else:
                    pending['has_data'] = True
            elif ev_code in self._ABS_MT_POSITION_X:
                pending['x'] = ev_value
                pending['has_data'] = True
            elif ev_code in self._ABS_MT_POSITION_Y:
                pending['y'] = ev_value
                pending['has_data'] = True

        elif ev_type in self._EV_KEY:
            if ev_code in self._BTN_TOUCH:
                if ev_value != 0:  # DOWN
                    pending['has_data'] = True
                    if not is_abs_device and 'cursor_x' not in pending:
                        pending['cursor_x'] = self.display_width / 2
                        pending['cursor_y'] = self.display_height / 2
                else:  # UP
                    if pending['has_data']:
                        result = self._make_event(
                            timestamp, device, pending, EventType.TOUCH_UP, start_time
                        )
                    pending['has_data'] = False
                    pending['abs_active'] = False
                    pending['rel_x'] = None
                    pending['rel_y'] = None

        elif ev_type in self._EV_REL:
            # Ignore REL noise on ABS touchscreens; only process for mouse/trackpads
            if not is_abs_device:
                if ev_code in self._REL_X:
                    pending['rel_x'] = (pending.get('rel_x') or 0) + ev_value
                elif ev_code in self._REL_Y:
                    pending['rel_y'] = (pending.get('rel_y') or 0) + ev_value

        elif ev_type in self._EV_SYN and ev_code in self._SYN_REPORT:
            rel_x = pending.get('rel_x') or 0
            rel_y = pending.get('rel_y') or 0
            if not is_abs_device and (rel_x != 0 or rel_y != 0):
                # REL-only device: accumulate movement into screen coordinates
                if 'cursor_x' not in pending:
                    pending['cursor_x'] = self.display_width / 2
                    pending['cursor_y'] = self.display_height / 2
                scale = 5  # empirical scale factor for REL -> screen px
                pending['cursor_x'] += rel_x * scale
                pending['cursor_y'] += rel_y * scale
                pending['cursor_x'] = max(0, min(self.display_width - 1, pending['cursor_x']))
                pending['cursor_y'] = max(0, min(self.display_height - 1, pending['cursor_y']))
                pending['x'] = pending['cursor_x']
                pending['y'] = pending['cursor_y']
                pending['has_data'] = True
                pending['source'] = 'rel'
                result = self._make_event(
                    timestamp, device, pending, EventType.TOUCH_MOVE, start_time
                )
                pending['rel_x'] = None
                pending['rel_y'] = None
            elif pending.get('has_data') and pending.get('x', -1) >= 0 and pending.get('y', -1) >= 0:
                pending['source'] = 'abs'
                if not pending.get('abs_active'):
                    event_type = EventType.TOUCH_DOWN
                    pending['abs_active'] = True
                else:
                    event_type = EventType.TOUCH_MOVE
                result = self._make_event(
                    timestamp, device, pending, event_type, start_time
                )

        return result

    def _make_event(
        self,
        timestamp: float,
        device: str,
        pending: dict,
        event_type: EventType,
        start_time: float
    ) -> TouchEvent:
        dev = self._devices.get(device)
        raw_x = pending['x']
        raw_y = pending['y']

        # REL events carry screen-oriented deltas; don't swap their axes.
        is_rel = pending.get('source') == 'rel'
        if dev and dev.max_x > dev.min_x and dev.max_y > dev.min_y and not is_rel:
            x_range = dev.max_x - dev.min_x
            y_range = dev.max_y - dev.min_y
            sensor_landscape = x_range > y_range
            display_landscape = self.display_width > self.display_height
            swap_xy = sensor_landscape != display_landscape

            # Force swap on small-range touch devices where the driver
            # only reports one axis during horizontal swipes.
            if not swap_xy and x_range > 0 and y_range > 0:
                if x_range < 1000 or y_range < 1000:
                    swap_xy = True

            if swap_xy:
                x = (raw_y - dev.min_y) / (dev.max_y - dev.min_y + 1) * self.display_width
                y = self.display_height - (raw_x - dev.min_x) / (dev.max_x - dev.min_x + 1) * self.display_height
            else:
                x = (raw_x - dev.min_x) / (dev.max_x - dev.min_x + 1) * self.display_width
                y = (raw_y - dev.min_y) / (dev.max_y - dev.min_y + 1) * self.display_height
        else:
            x = raw_x
            y = raw_y

        return TouchEvent(
            timestamp=timestamp - start_time,
            event_type=event_type,
            x=max(0, min(self.display_width, x)),
            y=max(0, min(self.display_height, y)),
            finger_id=pending.get('tracking_id', 0),
            raw_x=raw_x,
            raw_y=raw_y,
            device=device
        )

    def set_display_size(self, width: int, height: int):
        self.display_width = width
        self.display_height = height
