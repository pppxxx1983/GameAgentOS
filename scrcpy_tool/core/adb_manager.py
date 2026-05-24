"""
ADB Device Manager - detect connected Android devices.
"""
import subprocess
import threading
import time
from typing import List, Dict, Optional, Callable
from dataclasses import dataclass


@dataclass
class Device:
    serial: str
    status: str  # device, offline, unauthorized
    model: str = ""
    product: str = ""
    transport_id: str = ""


class ADBManager(threading.Thread):
    """Periodically scan ADB devices every 2 seconds."""

    def __init__(self, interval: float = 2.0, adb_path: str = "adb"):
        super().__init__(daemon=True)
        self.interval = interval
        self.adb_path = adb_path
        self._devices: Dict[str, Device] = {}
        self._lock = threading.Lock()
        self._running = False
        self._callbacks: List[Callable[[List[Device]], None]] = []

    def add_listener(self, callback: Callable[[List[Device]], None]):
        self._callbacks.append(callback)

    def remove_listener(self, callback: Callable[[List[Device]], None]):
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def get_devices(self) -> List[Device]:
        with self._lock:
            return list(self._devices.values())

    def get_device(self, serial: str) -> Optional[Device]:
        with self._lock:
            return self._devices.get(serial)

    def run(self):
        self._running = True
        while self._running:
            devices = self._scan()
            changed = False
            with self._lock:
                old_keys = set(self._devices.keys())
                new_keys = {d.serial for d in devices}
                if old_keys != new_keys:
                    changed = True
                else:
                    for d in devices:
                        old = self._devices.get(d.serial)
                        if old is None or old.status != d.status:
                            changed = True
                            break
                if changed:
                    self._devices = {d.serial: d for d in devices}

            if changed:
                for cb in self._callbacks:
                    try:
                        cb(devices)
                    except Exception:
                        pass

            time.sleep(self.interval)

    def stop(self):
        self._running = False

    def _scan(self) -> List[Device]:
        try:
            result = subprocess.run(
                [self.adb_path, "devices", "-l"],
                capture_output=True,
                text=True,
                timeout=5
            )
            lines = result.stdout.strip().splitlines()
            devices = []
            for line in lines[1:]:  # skip header
                parts = line.split()
                if len(parts) >= 2:
                    serial = parts[0]
                    status = parts[1]
                    props = {}
                    for p in parts[2:]:
                        if ":" in p:
                            k, v = p.split(":", 1)
                            props[k] = v
                    devices.append(Device(
                        serial=serial,
                        status=status,
                        model=props.get("model", ""),
                        product=props.get("product", ""),
                        transport_id=props.get("transport_id", "")
                    ))
            return devices
        except Exception:
            return []

    def get_display_size(self, serial: str) -> Optional[tuple]:
        """Get physical display size via adb shell wm size."""
        try:
            result = subprocess.run(
                [self.adb_path, "-s", serial, "shell", "wm", "size"],
                capture_output=True,
                text=True,
                timeout=5
            )
            # Output: Physical size: 1080x2400
            for line in result.stdout.splitlines():
                if "Physical size:" in line:
                    size_str = line.split(":")[1].strip()
                    w, h = map(int, size_str.split("x"))
                    return w, h
            return None
        except Exception as e:
            return None

    def get_touch_devices(self, serial: str) -> str:
        """Get getevent -lp output for touch device detection."""
        try:
            result = subprocess.run(
                [self.adb_path, "-s", serial, "shell", "getevent", "-lp"],
                capture_output=True,
                text=True,
                timeout=10
            )
            return result.stdout
        except Exception as e:
            return ""
