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

from pocketdesk.ui.status import StatusKind, tray_state, ui_state

LOGGER = logging.getLogger("pocketdesk.ui.gui")

if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    # Type declarations on private handles only. Do not touch the shared
    # ctypes.windll.user32: setting types there broke SendInput earlier.
    _user32.LoadIconW.restype = wintypes.HICON
    _user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]

    _user32.LoadCursorW.restype = ctypes.c_void_p
    _user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]

    _user32.RegisterClassExW.restype = wintypes.ATOM
    _user32.RegisterClassExW.argtypes = [ctypes.c_void_p]

    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]

    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]

    _user32.UpdateWindow.restype = wintypes.BOOL
    _user32.UpdateWindow.argtypes = [wintypes.HWND]

    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]

    _user32.SetWindowTextW.restype = wintypes.BOOL
    _user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]

    _user32.SendMessageW.restype = ctypes.c_long
    _user32.SendMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]

    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]

    _user32.GetMessageW.restype = ctypes.c_int
    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]

    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]

    _user32.DispatchMessageW.restype = ctypes.c_long
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

    _user32.DefWindowProcW.restype = ctypes.c_long
    _user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]

    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.DestroyWindow.argtypes = [wintypes.HWND]

    _user32.PostQuitMessage.argtypes = [ctypes.c_int]

    _user32.IsIconic.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]

    _user32.KillTimer.restype = wintypes.BOOL
    _user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]

    _user32.MessageBoxW.restype = ctypes.c_int
    _user32.MessageBoxW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.UINT,
    ]

    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]

    _user32.SetTimer.restype = ctypes.c_size_t
    _user32.SetTimer.argtypes = [
        wintypes.HWND,
        ctypes.c_size_t,
        wintypes.UINT,
        ctypes.c_void_p,
    ]

    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

    _gdi32.GetStockObject.restype = wintypes.HGDIOBJ
    _gdi32.GetStockObject.argtypes = [ctypes.c_int]

# Win32 constants
_WS_OVERLAPPEDWINDOW = 0x00CF0000
_WS_VISIBLE = 0x10000000
_WS_CHILD = 0x40000000
_WS_TABSTOP = 0x00010000
_SS_LEFT = 0x00000000
_BS_PUSHBUTTON = 0x00000000
_SW_SHOW = 5
_SW_SHOWNORMAL = 1
_SW_HIDE = 0
_SW_RESTORE = 9
_CW_USEDEFAULT = 0x80000000
_WM_CLOSE = 0x0010
_WM_DESTROY = 0x0002
_WM_COMMAND = 0x0111
_WM_TIMER = 0x0113
_WM_SETFONT = 0x0030
_WM_APP_SHOW = 0x8001
_WM_APP_QUIT = 0x8002
_IDC_ARROW = 32512
_COLOR_BTNFACE = 15
_DEFAULT_GUI_FONT = 17

_TIMER_ID = 1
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
        self._stop_requested = threading.Event()
        self._thread: threading.Thread | None = None
        self._hwnd: Any = None
        self._status_hwnd: Any = None
        self._title_hwnd: Any = None
        self._show_qr_hwnd: Any = None
        self._quit_hwnd: Any = None
        self._wndproc_ref: Any = None
        self._font: Any = None

    def start(self) -> bool:
        """Start the window on a background thread. Does not block."""
        if sys.platform != "win32":
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop_requested.clear()
        self._running = True
        try:
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="pocketdesk-gui"
            )
            self._thread.start()
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("gui unavailable: %s", type(exc).__name__)
            self._running = False
            return False
        return True

    def stop(self) -> None:
        self._stop_requested.set()
        self._running = False
        hwnd = self._hwnd
        if hwnd is not None:
            try:
                _user32.PostMessageW(hwnd, _WM_APP_QUIT, 0, 0)
            except Exception:
                LOGGER.debug("gui stop post failed", exc_info=True)
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self._hwnd = None

    def show(self) -> None:
        """Bring the window to the foreground, restoring it if minimized."""
        if sys.platform != "win32":
            return
        hwnd = self._hwnd
        if hwnd is None:
            return
        try:
            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, _SW_RESTORE)
            else:
                _user32.ShowWindow(hwnd, _SW_SHOW)
            _user32.SetForegroundWindow(hwnd)
        except Exception:
            LOGGER.debug("gui show failed", exc_info=True)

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
            if self._stop_requested.is_set():
                return
            self._create_window()
            if self._stop_requested.is_set():
                if self._hwnd is not None:
                    _user32.DestroyWindow(self._hwnd)
                return
            self._message_loop()
        except Exception as exc:
            LOGGER.exception("gui loop failed")
            try:
                _user32.MessageBoxW(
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
        if msg == _WM_TIMER:
            self._refresh()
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
        if msg == _WM_APP_SHOW:
            self.show()
            return 0
        if msg == _WM_CLOSE:
            # Hide instead of destroying so the tray can reopen the window.
            try:
                _user32.ShowWindow(hwnd, _SW_HIDE)
            except Exception:
                LOGGER.debug("gui hide failed", exc_info=True)
            return 0
        if msg == _WM_APP_QUIT:
            _user32.DestroyWindow(hwnd)
            return 0
        if msg == _WM_DESTROY:
            try:
                _user32.KillTimer(hwnd, _TIMER_ID)
            except Exception:
                LOGGER.debug("gui timer cleanup failed", exc_info=True)
            self._running = False
            _user32.PostQuitMessage(0)
            return 0
        return int(_user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def _create_window(self) -> None:
        hinstance = _kernel32.GetModuleHandleW(None)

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
        wc.hIcon = _user32.LoadIconW(None, ctypes.cast(32512, wintypes.LPCWSTR))
        wc.hCursor = _user32.LoadCursorW(None, ctypes.cast(32512, wintypes.LPCWSTR))
        wc.hbrBackground = ctypes.c_void_p(_COLOR_BTNFACE + 1)
        wc.lpszMenuName = None
        wc.lpszClassName = class_name
        wc.hIconSm = wc.hIcon
        _user32.RegisterClassExW(ctypes.byref(wc))

        screen_w = _user32.GetSystemMetrics(0)
        screen_h = _user32.GetSystemMetrics(1)
        win_w, win_h = 460, 200
        x = (screen_w - win_w) // 2
        y = (screen_h - win_h) // 2

        hwnd = _user32.CreateWindowExW(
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
        if not hwnd:
            raise RuntimeError("CreateWindowExW returned NULL")
        self._hwnd = hwnd

        self._font = _gdi32.GetStockObject(_DEFAULT_GUI_FONT)

        title = _user32.CreateWindowExW(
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

        status = _user32.CreateWindowExW(
            0,
            "STATIC",
            ui_state(StatusKind.STARTING).label,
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

        hint = _user32.CreateWindowExW(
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

        show_qr = _user32.CreateWindowExW(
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

        quit_btn = _user32.CreateWindowExW(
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
            _user32.SendMessageW(ctrl, _WM_SETFONT, self._font, 1)

        _user32.ShowWindow(hwnd, _SW_SHOWNORMAL)
        _user32.UpdateWindow(hwnd)
        _user32.SetTimer(hwnd, _TIMER_ID, int(self._poll_seconds * 1000), None)
        self._refresh()

    def _refresh(self) -> None:
        try:
            state = tray_state(self._snapshot())
        except Exception:
            LOGGER.debug("gui refresh failed", exc_info=True)
            state = ui_state(StatusKind.UNAVAILABLE)
        if self._status_hwnd is not None:
            _user32.SetWindowTextW(self._status_hwnd, state.label)

    def _message_loop(self) -> None:
        msg = wintypes.MSG()
        while self._running:
            ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0 or ret == -1:
                break
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))


# Convenience aliases for callers that expect other names.
Window = Gui
MainWindow = Gui
GuiWindow = Gui
