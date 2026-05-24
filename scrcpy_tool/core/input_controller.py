"""
Send input events from PC to Android device via adb shell input.
"""
import subprocess

try:
    from scrcpy import const as scrcpy_const
except Exception:
    scrcpy_const = None


class InputController:
    """Control Android device from PC via adb input commands."""

    def __init__(self, serial: str, scrcpy_client=None):
        self.serial = serial
        self.scrcpy_client = scrcpy_client

    def _scrcpy_control_ready(self) -> bool:
        return (
            self.scrcpy_client is not None
            and getattr(self.scrcpy_client, "control_socket", None) is not None
            and getattr(self.scrcpy_client, "resolution", None) is not None
        )

    def _run(self, args: list):
        cmd = ["adb", "-s", self.serial, "shell", "input"] + args
        try:
            subprocess.run(cmd, capture_output=True, timeout=5)
        except Exception:
            pass

    def tap(self, x: float, y: float):
        if self._scrcpy_control_ready() and scrcpy_const is not None:
            print(f"[SCRCPY] touch tap {int(x)} {int(y)}")
            control = self.scrcpy_client.control
            control.touch(int(x), int(y), scrcpy_const.ACTION_DOWN)
            control.touch(int(x), int(y), scrcpy_const.ACTION_UP)
            return
        print(f"[ADB] adb -s {self.serial} shell input tap {int(x)} {int(y)}")
        self._run(["tap", str(int(x)), str(int(y))])

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300):
        if self._scrcpy_control_ready():
            print(f"[SCRCPY] touch swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {duration_ms}")
            move_steps_delay = max(0.001, duration_ms / 1000 / 60)
            self.scrcpy_client.control.swipe(
                int(x1), int(y1), int(x2), int(y2),
                move_step_length=8,
                move_steps_delay=move_steps_delay,
            )
            return
        print(f"[ADB] adb -s {self.serial} shell input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {duration_ms}")
        self._run([
            "swipe",
            str(int(x1)), str(int(y1)),
            str(int(x2)), str(int(y2)),
            str(duration_ms)
        ])

    def keyevent(self, keycode: int):
        if self._scrcpy_control_ready() and scrcpy_const is not None:
            control = self.scrcpy_client.control
            control.keycode(keycode, scrcpy_const.ACTION_DOWN)
            control.keycode(keycode, scrcpy_const.ACTION_UP)
            return
        self._run(["keyevent", str(keycode)])

    def text(self, text: str):
        if self._scrcpy_control_ready():
            self.scrcpy_client.control.text(text)
            return
        self._run(["text", text])

    def home(self):
        self.keyevent(3)

    def back(self):
        self.keyevent(4)

    def recent(self):
        self.keyevent(187)

    def power(self):
        self.keyevent(26)
