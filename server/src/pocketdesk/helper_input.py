"""Dedicated pure-``SendInput`` thread for ``PocketDeskHelper``.

Must NEVER share a thread with ``mss`` or any GDI/window call: real Windows 11
``Winlogon`` testing proved that ``SendInput`` works in-process on a clean
thread attached with ``OpenInputDesktop(0, False, 0x01FF)`` + ``TokenUIAccess``.
"""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
from typing import Any

from pocketdesk.desktop import DesktopKind, detect_desktop_state
from pocketdesk.helper_protocol import (
    ButtonReq,
    ClickReq,
    HelperRequest,
    HotkeyReq,
    KeyReq,
    MoveReq,
    PointerAbsReq,
    ReleaseAllReq,
    ScrollReq,
    TapAbsReq,
    TextReq,
    ZoomReq,
)
from pocketdesk.input.keyboard import utf16_units
from pocketdesk.secure_desktop import InputDesktopAttachment

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_HWHEEL = 0x1000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

_BUTTON_FLAGS: dict[str, tuple[int, int]] = {
    "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
    "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
    "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
}

_NAMED_VK: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "capslock": 0x14,
    "esc": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "win": 0x5B,
    "cmd": 0x5B,
    **{f"f{n}": 0x6F + n for n in range(1, 25)},
}


def key_to_vk(name: str) -> int:
    """Map an allowlisted key name to its Windows virtual-key code."""
    lower = name.lower()
    if lower in _NAMED_VK:
        return _NAMED_VK[lower]
    if len(lower) == 1 and lower.isascii() and lower.isalnum():
        return ord(lower.upper())
    raise ValueError(f"unsupported key: {name}")


def _send_events(events: list[tuple[str, tuple[int, ...]]]) -> None:
    """Dispatch mouse/keyboard events using a private ``user32`` WinDLL."""
    if not events or sys.platform != "win32":
        return
    from ctypes import wintypes

    class _MouseInput(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _KeyboardInput(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _InputUnion(ctypes.Union):
        _fields_ = [("mi", _MouseInput), ("ki", _KeyboardInput)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]

    buf = (_Input * len(events))()
    for idx, (kind, args) in enumerate(events):
        if kind == "mouse":
            dx, dy, data, flags = args
            buf[idx].type = _INPUT_MOUSE
            buf[idx].u.mi = _MouseInput(dx, dy, data, flags, 0, 0)
        else:
            vk, scan, flags = args
            buf[idx].type = _INPUT_KEYBOARD
            buf[idx].u.ki = _KeyboardInput(vk, scan, flags, 0, 0)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    sent = int(user32.SendInput(len(events), buf, ctypes.sizeof(_Input)))
    if sent != len(events):
        err = ctypes.get_last_error()
        raise OSError(err, f"SendInput sent {sent}/{len(events)} (winerror={err})")


def _norm_abs(x: float, y: float, rect: list[int] | None) -> tuple[int, int]:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    if rect is not None:
        left, top, width, height = rect
    else:
        left = 0
        top = 0
        width = max(1, int(user32.GetSystemMetrics(0)))
        height = max(1, int(user32.GetSystemMetrics(1)))
    v_left = int(user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
    v_top = int(user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
    v_w = max(1, int(user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)))
    v_h = max(1, int(user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)))
    px = left + round(x * max(0, width - 1))
    py = top + round(y * max(0, height - 1))
    nx = int(max(0, min(65535, ((px - v_left) * 65535) // max(1, v_w - 1))))
    ny = int(max(0, min(65535, ((py - v_top) * 65535) // max(1, v_h - 1))))
    return nx, ny


def build_input_events(
    req: HelperRequest,
    held_buttons: set[str],
    held_vks: set[int],
    norm_fn: Any = _norm_abs,
) -> list[tuple[str, tuple[int, ...]]]:
    """Translate a validated request into pure SendInput event tuples."""
    events: list[tuple[str, tuple[int, ...]]] = []
    if isinstance(req, MoveReq):
        events.append(("mouse", (req.dx, req.dy, 0, _MOUSEEVENTF_MOVE)))
    elif isinstance(req, ClickReq):
        down, up = _BUTTON_FLAGS[req.button]
        for _ in range(req.count):
            events.append(("mouse", (0, 0, 0, down)))
            events.append(("mouse", (0, 0, 0, up)))
    elif isinstance(req, ButtonReq):
        down, up = _BUTTON_FLAGS[req.button]
        if req.op == "down":
            events.append(("mouse", (0, 0, 0, down)))
            held_buttons.add(req.button)
        else:
            events.append(("mouse", (0, 0, 0, up)))
            held_buttons.discard(req.button)
    elif isinstance(req, ScrollReq):
        if req.dy:
            events.append(
                ("mouse", (0, 0, (req.dy * 120) & 0xFFFFFFFF, _MOUSEEVENTF_WHEEL))
            )
        if req.dx:
            events.append(
                ("mouse", (0, 0, (req.dx * 120) & 0xFFFFFFFF, _MOUSEEVENTF_HWHEEL))
            )
    elif isinstance(req, ZoomReq):
        if req.steps:
            ctrl_already_held = 0x11 in held_vks
            if not ctrl_already_held:
                events.append(("key", (0x11, 0, 0)))
            direction = (120 if req.steps > 0 else -120) & 0xFFFFFFFF
            for _ in range(abs(req.steps)):
                events.append(("mouse", (0, 0, direction, _MOUSEEVENTF_WHEEL)))
            if not ctrl_already_held:
                events.append(("key", (0x11, 0, _KEYEVENTF_KEYUP)))
    elif isinstance(req, TapAbsReq):
        nx, ny = norm_fn(req.x, req.y, req.rect)
        move = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
        down, up = _BUTTON_FLAGS[req.button]
        events.append(("mouse", (nx, ny, 0, move)))
        events.append(("mouse", (nx, ny, 0, move | down)))
        events.append(("mouse", (nx, ny, 0, move | up)))
    elif isinstance(req, PointerAbsReq):
        nx, ny = norm_fn(req.x, req.y, req.rect)
        move = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
        down, up = _BUTTON_FLAGS[req.button]
        if req.action == "down":
            events.append(("mouse", (nx, ny, 0, move | down)))
            held_buttons.add(req.button)
        elif req.action == "up":
            events.append(("mouse", (nx, ny, 0, move | up)))
            held_buttons.discard(req.button)
        else:
            events.append(("mouse", (nx, ny, 0, move)))
    elif isinstance(req, KeyReq):
        vk = key_to_vk(req.key)
        if req.action == "press":
            events.append(("key", (vk, 0, 0)))
            events.append(("key", (vk, 0, _KEYEVENTF_KEYUP)))
        elif req.action == "down":
            events.append(("key", (vk, 0, 0)))
            held_vks.add(vk)
        else:
            events.append(("key", (vk, 0, _KEYEVENTF_KEYUP)))
            held_vks.discard(vk)
    elif isinstance(req, HotkeyReq):
        vks = [key_to_vk(k) for k in req.keys]
        for vk in vks:
            events.append(("key", (vk, 0, 0)))
        for vk in reversed(vks):
            events.append(("key", (vk, 0, _KEYEVENTF_KEYUP)))
    elif isinstance(req, TextReq):
        for ch in req.text:
            if ch == "\n":
                events.append(("key", (0x0D, 0, 0)))
                events.append(("key", (0x0D, 0, _KEYEVENTF_KEYUP)))
            elif ch == "\t":
                events.append(("key", (0x09, 0, 0)))
                events.append(("key", (0x09, 0, _KEYEVENTF_KEYUP)))
            else:
                for unit in utf16_units(ch):
                    events.append(("key", (0, unit, _KEYEVENTF_UNICODE)))
                    events.append(
                        ("key", (0, unit, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP))
                    )
    elif isinstance(req, ReleaseAllReq):
        for button in list(held_buttons):
            events.append(("mouse", (0, 0, 0, _BUTTON_FLAGS[button][1])))
        held_buttons.clear()
        for vk in list(held_vks):
            events.append(("key", (vk, 0, _KEYEVENTF_KEYUP)))
        held_vks.clear()
    return events


class HelperInputThread:
    """Clean dedicated thread for ``SendInput`` on secure desktops."""

    def __init__(self, send_fn: Any = _send_events) -> None:
        self._send = send_fn
        self._jobs: queue.Queue[
            tuple[HelperRequest, queue.Queue[tuple[bool, str]]] | None
        ] = queue.Queue(maxsize=128)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._started = False
        self._held_buttons: set[str] = set()
        self._held_vks: set[int] = set()

    def start(self) -> None:
        with self._lock:
            if not self._started:
                self._thread = threading.Thread(
                    target=self._loop, name="helper-input", daemon=True
                )
                self._started = True
                self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            thread = self._thread
            has_held = bool(self._held_buttons or self._held_vks)
        if has_held:
            reply: queue.Queue[tuple[bool, str]] = queue.Queue(maxsize=1)
            try:
                self._jobs.put((ReleaseAllReq(op="release_all"), reply), timeout=0.5)
                reply.get(timeout=2.0)
            except (queue.Full, queue.Empty):
                pass
        with self._lock:
            self._thread = None
            self._started = False
        try:
            self._jobs.put_nowait(None)
        except queue.Full:
            pass
        if thread is not None:
            thread.join(timeout=2.0)

    def dispatch(
        self, req: HelperRequest, *, timeout_s: float = 2.0
    ) -> tuple[bool, str]:
        self.start()
        reply: queue.Queue[tuple[bool, str]] = queue.Queue(maxsize=1)
        try:
            self._jobs.put((req, reply), timeout=0.5)
        except queue.Full:
            return False, "input queue full"
        try:
            return reply.get(timeout=timeout_s)
        except queue.Empty:
            return False, "input timed out"

    def release_all(self) -> None:
        with self._lock:
            has_held = bool(self._held_buttons or self._held_vks)
        if has_held:
            self.dispatch(ReleaseAllReq(op="release_all"))

    def _loop(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:
                return
            req, reply = item
            reply.put(self._apply(req))

    def _apply(self, req: HelperRequest) -> tuple[bool, str]:
        state = detect_desktop_state()
        if state.kind is DesktopKind.NONE:
            return False, "no active console desktop"
        attachment = InputDesktopAttachment()
        attached = False
        try:
            if state.is_secure:
                attachment.__enter__()
                attached = True
            with self._lock:
                next_buttons = set(self._held_buttons)
                next_vks = set(self._held_vks)
            events = build_input_events(req, next_buttons, next_vks)
            self._send(events)
            with self._lock:
                self._held_buttons = next_buttons
                self._held_vks = next_vks
            return True, ""
        except Exception as exc:  # noqa: BLE001
            return False, type(exc).__name__
        finally:
            if attached:
                attachment.__exit__(None, None, None)
