"""Entry point: ``python -m pocketdesk``."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import sys
import threading
from pathlib import Path
from typing import Any

from pocketdesk import __version__
from pocketdesk.agent_main import run_agent
from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings, load_settings, setup_logging
from pocketdesk.input.hotkeys import PynputHotkeyListener
from pocketdesk.ui.gui import Gui
from pocketdesk.ui.tray import Tray, TrayActions

LOGGER = logging.getLogger("pocketdesk")


async def _monitor_desktop(server: PocketDeskServer) -> None:
    while True:
        if not getattr(server, "service_mode", False):
            await server.refresh_desktop_state()
        await asyncio.sleep(2.0)


async def run(
    settings: Settings,
    service_mode: bool = False,
    relay: bool = False,
    relay_port: int = 8767,
    relay_url: str = "",
    relay_cert: str = "",
    relay_key: str = "",
    relay_public_url: str = "",
) -> None:
    """Start the server, tray and panic hotkey until the tray asks to quit."""
    agent_port = 8766 if service_mode else 0
    server = PocketDeskServer(
        settings,
        service_mode=service_mode,
        agent_ipc_port=agent_port,
        relay_url=relay_url or getattr(settings, "relay_url", ""),
    )
    await server.start()
    relay_runner = None
    if relay:
        import ssl

        from aiohttp import web

        from pocketdesk.relay.service import RelayService

        if not relay_cert or not relay_key:
            raise RuntimeError(
                "--relay requires --relay-cert and --relay-key (HTTPS/WSS only)"
            )
        tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls_context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls_context.load_cert_chain(relay_cert, relay_key)
        relay_service = RelayService(
            require_tls=True,
            public_url=relay_public_url,
            max_session_bytes=settings.relay_session_max_bytes,
        )
        relay_app = relay_service.app()
        relay_runner = web.AppRunner(relay_app)
        await relay_runner.setup()
        relay_site = web.TCPSite(
            relay_runner, "0.0.0.0", relay_port, ssl_context=tls_context
        )
        await relay_site.start()
        LOGGER.info("relay listening with TLS on port %d", relay_port)
    gui = None
    actions = TrayActions(
        show_qr=server.display_qr,
        show_pair_code=server.show_pairing_code,
        disconnect=server.request_disconnect,
        revoke=server.request_revoke,
        revoke_all=server.request_revoke_all,
        set_allow_system=server.request_set_allow_system_actions,
        set_unattended=server.set_device_unattended,
        set_permission=server.set_device_permission,
        pause=server.request_pause,
        resume=server.request_resume,
        panic=server.request_panic,
        quit=server.request_stop,
        show_window=lambda: gui.show() if gui is not None else None,
    )
    desktop_task = asyncio.create_task(_monitor_desktop(server))
    tray = None
    hotkey = None
    if not service_mode:
        tray = Tray(server.snapshot, actions, settings.panic_hotkey)
        gui = Gui(server.snapshot, actions, settings.panic_hotkey)

        def _notify(device: str) -> None:
            if tray is not None:
                tray.notify(device)
            if gui is not None:
                gui.notify(device)

        def _notify_file(name: str, size: int) -> None:
            if tray is not None:
                tray.notify_file(name, size)
            if gui is not None:
                gui.notify_file(name, size)

        def _notify_approval(device: str, code: str) -> None:
            if tray is not None:
                tray.notify_approval(device, code)
            if gui is not None:
                gui.notify_approval(device, code)

        server.set_notifier(_notify)
        server.set_file_notifier(_notify_file)
        server.set_approval_notifier(_notify_approval)
        tray.start()
        if not gui.start():
            LOGGER.warning("GUI window unavailable; tray icon only")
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
        desktop_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await desktop_task
        if hotkey is not None:
            hotkey.stop()
        LOGGER.info("PocketDesk stopping")
        if gui is not None:
            gui.stop()
        if tray is not None:
            tray.stop()
        if relay_runner is not None:
            await relay_runner.cleanup()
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
            ctypes.windll.user32.MessageBoxW(None, message, "PocketDesk", 0x10)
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
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    hwnd = user32.FindWindowW("PocketDeskGuiWindow", None)
    if hwnd:
        user32.PostMessageW(hwnd, 0x8001, 0, 0)  # _WM_APP_SHOW
    return True


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--service", action="store_true")
    parser.add_argument("--agent", action="store_true")
    parser.add_argument("--relay", action="store_true")
    parser.add_argument("--relay-port", type=int, default=8767)
    parser.add_argument("--relay-url", default="")
    parser.add_argument("--relay-cert", default="")
    parser.add_argument("--relay-key", default="")
    parser.add_argument("--relay-public-url", default="")
    parser.add_argument("--service-host", default="127.0.0.1")
    parser.add_argument("--service-port", type=int, default=8766)
    args, _ = parser.parse_known_args()
    if not args.agent and not args.service and _already_running():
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
        if args.agent:
            token = None
            try:
                from pocketdesk.agent_ipc import agent_token_path

                token_path = agent_token_path(settings)
                if token_path.exists():
                    token = token_path.read_text(encoding="utf-8").strip()
            except OSError:
                token = None
            asyncio.run(run_agent(args.service_host, args.service_port, token))
        elif args.service:
            asyncio.run(
                run(
                    settings,
                    service_mode=True,
                    relay=args.relay,
                    relay_port=args.relay_port,
                    relay_url=args.relay_url,
                    relay_cert=args.relay_cert,
                    relay_key=args.relay_key,
                    relay_public_url=args.relay_public_url,
                )
            )
        else:
            asyncio.run(
                run(
                    settings,
                    relay=args.relay,
                    relay_port=args.relay_port,
                    relay_url=args.relay_url,
                    relay_cert=args.relay_cert,
                    relay_key=args.relay_key,
                    relay_public_url=args.relay_public_url,
                )
            )
    except KeyboardInterrupt:
        LOGGER.info("PocketDesk stopped")
    except Exception as exc:
        LOGGER.exception("PocketDesk failed to start")
        if args.agent:
            # The service supervises and restarts the agent; do not show a
            # dialog on the user's desktop for a failed handshake.
            raise SystemExit(1) from exc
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
