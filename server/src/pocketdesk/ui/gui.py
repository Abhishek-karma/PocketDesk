"""Optional native status window for the Windows build (GUI + tray).

The windowed EXE has no console, so a person who installs PocketDesk may
not see that the server is running.  This module adds a small status window
that runs alongside the tray icon.  It uses only the standard library and
the Win32 API, so it needs no extra dependency.  On non-Windows hosts
``start()`` returns ``False`` and the tray remains the only UI.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

LOGGER = logging.getLogger("pocketdesk.ui.gui")

if sys.platform == "win32":
    from ctypes import wintypes

# Win32 constants
_WS_OVERLAPPEDWINDOW = 0x00CF0000
_WS_VISIBLE = 0x10000000
_WS_CHILD = 0x40000000
_WS_TABSTOP = 0x00010000
_SS_LEFT = 0x00000000
_BS_PUSHBUTTON = 0x00000000
_SW_SHOW = 5
_SW_SHOWNORMAL = 1
_CW_USEDEFAULT = 0x80000000
_WM_CLOSE = 0x0010
_WM_DESTROY = 0x0002
_WM_COMMAND = 0x0111
_WM_TIMER = 0x0113
_WM_SETFONT = 0x0030
_IDC_ARROW = 32512
_COLOR_BTNFACE = 15
_DEFAULT_GUI_FONT = 17

_BTN_SHOW_QR = 1001
_BTN_QUIT = 1002


class Gui:
    """A small status window that mirrors the tray's state polling."""

    def __init__(
        self,
        snapshot: Callable[[], Any],
        actions: Any,
        hotkey: str = "",
        poll_seconds: float = 1.0,
    ) -> None:
        self._snapshot = snapshot
        self._actions = actions
        self._hotkey = hotkey
        self._poll_seconds = poll_seconds
        self._running = False
        self._thread: threading.Thread | None = None
        self._hwnd: Any = None
        self._status_hwnd: Any = None
        self._title_hwnd: Any = None
        self._show_qr_hwnd: Any = None
        self._quit_hwnd: Any = None
        self._wndproc_ref: Any = None
        self._font: Any = None

    def start(self) -> bool:
        """Start the window. Returns False when no GUI is available."""
        if sys.platform != "win32":
            return False
        try:
            self._running = True
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="pocketdesk-gui"
            )
            self._thread.start()
            return True
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("gui unavailable: %s", type(exc).__name__)
            self._running = False
            return False

    def stop(self) -> None:
        self._running = False
        hwnd = self._hwnd
        if hwnd is not None:
            try:
                ctypes.windll.user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
            except Exception:
                LOGGER.debug("gui stop post failed", exc_info=True)
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self._hwnd = None

    def notify(self, device: str) -> None:
        """No-op: the tray already shows the notification toast."""

    def notify_file(self, name: str, size: int) -> None:
        """No-op: the tray already shows the notification toast."""

    def notify_approval(self, device: str, code: str) -> None:
        """No-op: the tray already shows the approval code."""

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    def _run(self) -> None:
        try:
            self._create_window()
            self._message_loop()
        except Exception as exc:
            LOGGER.exception("gui loop failed")
            try:
                ctypes.windll.user32.MessageBoxW(
                    None,
                    f"PocketDesk GUI failed to start:\n{type(exc).__name__}: {exc}",
                    "PocketDesk",
                    0x10,
                )
            except Exception:
                LOGGER.debug("could not show gui error dialog", exc_info=True)
        finally:
            self._running = False

    def _wndproc(self, hwnd: Any, msg: int, wparam: int, lparam: int) -> int:
        user32 = ctypes.windll.user32
        if msg == _WM_TIMER:
            self._refresh(hwnd)
            return 0
        if msg == _WM_COMMAND:
            if lparam == self._show_qr_hwnd:
                try:
                    self._actions.show_qr()
                except Exception:
                    LOGGER.exception("gui show qr failed")
                return 0
            if lparam == self._quit_hwnd:
                try:
                    self._actions.quit()
                except Exception:
                    LOGGER.exception("gui quit action failed")
                return 0
        if msg == _WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == _WM_DESTROY:
            self._running = False
            user32.PostQuitMessage(0)
            return 0
        return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def _create_window(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        gdi32 = ctypes.windll.gdi32
        hinstance = kernel32.GetModuleHandleW(None)

        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_long,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )
        self._wndproc_ref = WNDPROC(self._wndproc)

        class_name = "PocketDeskGuiWindow"
        class _WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint),
                ("style", ctypes.c_uint),
                ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.c_void_p),
                ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p),
                ("hIconSm", ctypes.c_void_p),
            ]

        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(wc)
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = hinstance
        wc.hIcon = user32.LoadIconW(None, 32512)  # IDI_APPLICATION
        wc.hCursor = user32.LoadCursorW(None, _IDC_ARROW)
        wc.hbrBackground = ctypes.c_void_p(gdi32.GetStockObject(_COLOR_BTNFACE + 1))
        wc.lpszMenuName = None
        wc.lpszClassName = class_name
        wc.hIconSm = wc.hIcon
        user32.RegisterClassExW(ctypes.byref(wc))

        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        win_w, win_h = 460, 200
        x = (screen_w - win_w) // 2
        y = (screen_h - win_h) // 2

        hwnd = user32.CreateWindowExW(
            0,
            class_name,
            "PocketDesk",
            _WS_OVERLAPPEDWINDOW | _WS_VISIBLE,
            x,
            y,
            win_w,
            win_h,
            None,
            None,
            hinstance,
            None,
        )
        self._hwnd = hwnd

        self._font = gdi32.GetStockObject(_DEFAULT_GUI_FONT)

        title = user32.CreateWindowExW(
            0,
            "STATIC",
            "PocketDesk server",
            _WS_CHILD | _WS_VISIBLE | _SS_LEFT,
            16,
            14,
            420,
            22,
            hwnd,
            None,
            hinstance,
            None,
        )
        self._title_hwnd = title

        status = user32.CreateWindowExW(
            0,
            "STATIC",
            "Starting...",
            _WS_CHILD | _WS_VISIBLE | _SS_LEFT,
            16,
            42,
            420,
            40,
            hwnd,
            None,
            hinstance,
            None,
        )
        self._status_hwnd = status

        hint = user32.CreateWindowExW(
            0,
            "STATIC",
            "The server runs in the background. Use the tray icon for controls.",
            _WS_CHILD | _WS_VISIBLE | _SS_LEFT,
            16,
            86,
            420,
            32,
            hwnd,
            None,
            hinstance,
            None,
        )

        show_qr = user32.CreateWindowExW(
            0,
            "BUTTON",
            "Show pairing QR",
            _WS_CHILD | _WS_VISIBLE | _BS_PUSHBUTTON | _WS_TABSTOP,
            16,
            130,
            140,
            30,
            hwnd,
            None,
            hinstance,
            None,
        )
        self._show_qr_hwnd = show_qr

        quit_btn = user32.CreateWindowExW(
            0,
            "BUTTON",
            "Quit",
            _WS_CHILD | _WS_VISIBLE | _BS_PUSHBUTTON | _WS_TABSTOP,
            170,
            130,
            80,
            30,
            hwnd,
            None,
            hinstance,
            None,
        )
        self._quit_hwnd = quit_btn

        for ctrl in (title, status, hint, show_qr, quit_btn):
            user32.SendMessageW(ctrl, _WM_SETFONT, self._font, 1)

        user32.ShowWindow(hwnd, _SW_SHOWNORMAL)
        user32.UpdateWindow(hwnd)
        user32.SetTimer(hwnd, 1, int(self._poll_seconds * 1000), None)
        self._refresh(hwnd)

    def _refresh(self, hwnd: Any) -> None:
        try:
            snap = self._snapshot()
            label_text = "PocketDesk running"
            try:
                from pocketdesk.ui.tray import tray_state

                label_text = tray_state(snap).label
            except Exception:
                LOGGER.debug("tray_state unavailable", exc_info=True)
            user32 = ctypes.windll.user32
            if self._status_hwnd is not None:
                user32.SetWindowTextW(self._status_hwnd, label_text)
            user32.SetWindowTextW(hwnd, f"PocketDesk - {label_text}")
        except Exception:
            LOGGER.debug("gui refresh failed", exc_info=True)

    def _message_loop(self) -> None:
        user32 = ctypes.windll.user32
        msg = wintypes.MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0 or ret == -1:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


# Convenience aliases for callers that expect other names.
Window = Gui
MainWindow = Gui
GuiWindow = Gui