"""Entry point: ``python -m pocketdesk`` (normal-user tray app)."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import sys
import threading
from pathlib import Path
from typing import Any

from pocketdesk import __version__
from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings, load_settings, setup_logging
from pocketdesk.input.hotkeys import PynputHotkeyListener
from pocketdesk.ui.gui import (
    WINDOW_TITLE,
    Gui,
    WindowInfo,
    build_settings_rows,
    has_webview2_runtime,
    show_webview2_missing_dialog,
)
from pocketdesk.ui.tray import Tray, TrayActions

LOGGER = logging.getLogger("pocketdesk")


def _window_info(server: PocketDeskServer) -> WindowInfo:
    address = ""
    if server.addresses:
        address = f"{server._qr_address()}:{server.port}"
    fp_short = ""
    qr_url = ""
    if server.tls is not None:
        fp = server.tls.fingerprint
        fp_short = f"{fp[:4]} {fp[4:8]} … {fp[-4:]}"
        try:
            qr_url = server.qr_url()
        except Exception:  # noqa: BLE001
            qr_url = ""
    return WindowInfo(
        address=address,
        cert_fp_short=fp_short,
        qr_url=qr_url,
        settings_rows=build_settings_rows(server.settings),
    )


async def run(
    settings: Settings,
    *,
    gui: Gui | None = None,
    stop_gui_on_exit: bool = True,
) -> None:
    """Start the server, tray and panic hotkey until the tray or window quits."""
    server = PocketDeskServer(settings)
    await server.start()
    active_gui = (
        gui
        if gui is not None
        else Gui(
            server.snapshot,
            object(),
            settings.panic_hotkey,
        )
    )
    actions = TrayActions(
        show_qr=server.display_qr,
        show_pair_code=server.show_pairing_code,
        disconnect=server.request_disconnect,
        revoke=server.request_revoke,
        revoke_all=server.request_revoke_all,
        set_allow_system=server.request_set_allow_system_actions,
        set_permission=server.set_device_permission,
        pause=server.request_pause,
        resume=server.request_resume,
        panic=server.request_panic,
        quit=server.request_stop,
        show_window=active_gui.show,
        rename_device=server.rename_device,
        allow_pairing=server.allow_pairing,
        deny_pairing=server.deny_pairing,
    )
    active_gui.bind(server.snapshot, actions, lambda: _window_info(server))
    tray = Tray(server.snapshot, actions, settings.panic_hotkey)

    def _notify(device: str) -> None:
        tray.notify(device)
        active_gui.notify(device)

    def _notify_file(name: str, size: int) -> None:
        tray.notify_file(name, size)
        active_gui.notify_file(name, size)

    def _notify_pairing(device: str) -> None:
        tray.notify_pairing(device)
        active_gui.notify_pairing(device)

    server.set_notifier(_notify)
    server.set_file_notifier(_notify_file)
    server.set_pairing_notifier(_notify_pairing)
    tray.start()
    hotkey = None
    try:
        hotkey = PynputHotkeyListener(settings.panic_hotkey, server.request_panic)
        hotkey.start()
    except Exception:
        LOGGER.exception("could not register the panic hotkey")
    try:
        await server.wait()
    except asyncio.CancelledError:
        pass
    finally:
        if hotkey is not None:
            hotkey.stop()
        LOGGER.info("PocketDesk stopping")
        if stop_gui_on_exit:
            active_gui.stop()
        tray.stop()
        await server.stop()
        LOGGER.info("PocketDesk stopped")


def _enable_dpi_awareness() -> None:
    """Make pynput and mss agree on physical pixels (Windows only)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001 - best-effort on older Windows
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            LOGGER.debug("DPI awareness unavailable", exc_info=True)


def _frozen_log_file(settings: Settings) -> Path | None:
    """Use a rotating log file when the windowed EXE has no console."""
    if getattr(sys, "frozen", False):
        return settings.config_dir / "logs" / "pocketdesk.log"
    return None


def _show_startup_error(message: str) -> None:
    """Show a native dialog from a windowed build; log/print otherwise."""
    LOGGER.error("%s", message)
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, WINDOW_TITLE, 0x10)
            return
        except Exception:
            LOGGER.debug("could not show the startup dialog", exc_info=True)
    if sys.stderr is not None:
        print(message, file=sys.stderr)


_instance_mutex: Any = None


def _already_running() -> bool:
    """Return True if another PocketDesk instance is already running."""
    global _instance_mutex
    if sys.platform != "win32" or _instance_mutex is not None:
        return False
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    _instance_mutex = kernel32.CreateMutexW(None, False, "Local\\PocketDeskServer")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    hwnd = user32.FindWindowW(None, WINDOW_TITLE)
    if hwnd:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
    return True


def _run_with_windows_gui(settings: Settings) -> None:
    """Run the asyncio server on a background thread and pywebview on main."""
    gui = Gui(lambda: None, object(), settings.panic_hotkey)
    error_box: list[BaseException] = []

    def _serve() -> None:
        try:
            asyncio.run(run(settings, gui=gui, stop_gui_on_exit=True))
        except BaseException as exc:  # noqa: BLE001
            error_box.append(exc)
        finally:
            gui.stop()

    server_thread = threading.Thread(
        target=_serve, daemon=True, name="pocketdesk-server"
    )
    server_thread.start()
    opened = gui.run_blocking()
    if opened:
        server_thread.join(timeout=5.0)
    else:
        server_thread.join()
    if error_box:
        raise error_box[0]


def main() -> None:
    if len(sys.argv) >= 2:
        flag = sys.argv[1]
        if flag == "--helper-service":
            from pocketdesk.helper_service import run_service_dispatcher

            run_service_dispatcher()
            return
        if flag == "--helper-worker":
            from pocketdesk.helper_worker import main as worker_main

            raise SystemExit(worker_main())
    if _already_running():
        raise SystemExit(0)
    _enable_dpi_awareness()
    try:
        settings = load_settings()
    except Exception as exc:
        _show_startup_error(f"PocketDesk could not load its settings:\n{exc}")
        raise SystemExit(1) from exc
    log_file = _frozen_log_file(settings)
    setup_logging(settings.log_level, log_file)

    def _unraisable(args: Any) -> None:
        LOGGER.error("Unraisable exception", exc_info=args.exc_value)

    sys.unraisablehook = _unraisable
    threading.excepthook = lambda args: LOGGER.error(
        "Uncaught thread exception", exc_info=args.exc_value
    )
    LOGGER.info("PocketDesk %s starting on port %d", __version__, settings.port)
    try:
        if sys.platform == "win32":
            if has_webview2_runtime():
                _run_with_windows_gui(settings)
            else:
                show_webview2_missing_dialog()
                asyncio.run(run(settings))
        else:
            asyncio.run(run(settings))
    except KeyboardInterrupt:
        LOGGER.info("PocketDesk stopped")
    except Exception as exc:
        LOGGER.exception("PocketDesk failed to start")
        detail = f"{type(exc).__name__}: {exc}"
        if log_file is not None:
            detail += f"\n\nDetails: {log_file}"
        _show_startup_error(
            f"PocketDesk could not start.\n\n{detail}\n\n"
            "If another copy is already running, use its tray icon."
        )
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
