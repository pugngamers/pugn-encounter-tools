"""Windows XInput -> PokéBot manual-mode GBA buttons.
Reads controller 0-3; no third-party packages needed.
"""
import ctypes
import os
import time
from ctypes import wintypes

class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [("wButtons", wintypes.WORD), ("bLeftTrigger", ctypes.c_ubyte),
                ("bRightTrigger", ctypes.c_ubyte), ("sThumbLX", ctypes.c_short),
                ("sThumbLY", ctypes.c_short), ("sThumbRX", ctypes.c_short),
                ("sThumbRY", ctypes.c_short)]

class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", XINPUT_GAMEPAD)]

class GamepadPoller:
    def __init__(self):
        self._get_state = None
        self._held = set()
        self._last_poll = 0.0
        if os.name == "nt":
            for lib in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
                try:
                    dll = ctypes.WinDLL(lib)
                    fn = dll.XInputGetState
                    fn.argtypes = [wintypes.DWORD, ctypes.POINTER(XINPUT_STATE)]
                    fn.restype = wintypes.DWORD
                    self._get_state = fn
                    self._dll = dll
                    break
                except (OSError, AttributeError):
                    continue

    def update(self, emulator, manual: bool):
        if emulator is None:
            return
        if not manual:
            # Only release inputs this module itself held.
            self._release_all(emulator)
            return
        now = time.monotonic()
        if now - self._last_poll < 1 / 90:
            return
        self._last_poll = now
        if self._get_state is None:
            return
        state = XINPUT_STATE()
        connected = False
        for index in range(4):
            if self._get_state(index, ctypes.byref(state)) == 0:
                connected = True
                break
        if not connected:
            self._release_all(emulator)
            return
        g = state.Gamepad
        b = g.wButtons
        threshold = 12000
        wanted = set()
        if b & 0x0001 or g.sThumbLY > threshold: wanted.add("Up")
        if b & 0x0002 or g.sThumbLY < -threshold: wanted.add("Down")
        if b & 0x0004 or g.sThumbLX < -threshold: wanted.add("Left")
        if b & 0x0008 or g.sThumbLX > threshold: wanted.add("Right")
        if b & 0x1000: wanted.add("A")
        if b & 0x2000: wanted.add("B")
        if b & 0x0010: wanted.add("Start")  # Menu
        if b & 0x0020: wanted.add("Select")  # View
        if b & 0x0100: wanted.add("L")
        if b & 0x0200: wanted.add("R")
        for key in self._held - wanted:
            emulator.release_button(key)
        for key in wanted - self._held:
            emulator.hold_button(key)
        self._held = wanted

    def _release_all(self, emulator):
        for key in self._held:
            emulator.release_button(key)
        self._held.clear()
