"""Entry point: ``python -m pocketdesk``."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import sys
from pathlib import Path

from pocketdesk import __version__
from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings, load_settings, setup_logging
from pocketdesk.input.hotkeys import PynputHotkeyListener
from pocketdesk.ui.tray import Tray, TrayActions

LOGGER = logging.getLogger("pocketdesk")


async def _run_agent(host: str, port: int) -> None:

    _reader, writer = await asyncio.open_connection(host, port)
    writer.write(b'{"t":"hello"}\n')
    await writer.drain()
    try:
        while True:
            writer.write(b'{"t":"heartbeat"}\n')
            await writer.drain()
            await asyncio.sleep(2.0)
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


async def _monitor_desktop(server: PocketDeskServer) -> None:
    while True:
        if not getattr(server, "service_mode", False):
            await server.ws_server.refresh_desktop()
        await asyncio.sleep(2.0)


async def run(settings: Settings, service_mode: bool = False) -> None:
    """Start the server, tray and panic hotkey until the tray asks to quit."""
    agent_port = 8766 if service_mode else 0
    server = PocketDeskServer(
        settings, service_mode=service_mode, agent_ipc_port=agent_port
    )
    await server.start()
    actions = TrayActions(
        show_qr=server.display_qr,
        disconnect=server.request_disconnect,
        revoke=server.request_revoke,
        revoke_all=server.request_revoke_all,
        set_allow_system=server.request_set_allow_system_actions,
        pause=server.request_pause,
        resume=server.request_resume,
        panic=server.request_panic,
        quit=server.request_stop,
    )
    desktop_task = asyncio.create_task(_monitor_desktop(server))
    tray = None
    hotkey = None
    if not service_mode:
        tray = Tray(server.snapshot, actions, settings.panic_hotkey)
        server.set_notifier(tray.notify)
        server.set_file_notifier(tray.notify_file)
        tray.start()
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
        if tray is not None:
            tray.stop()
        await server.stop()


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


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--service", action="store_true")
    parser.add_argument("--agent", action="store_true")
    parser.add_argument("--service-host", default="127.0.0.1")
    parser.add_argument("--service-port", type=int, default=8766)
    args, _ = parser.parse_known_args()
    _enable_dpi_awareness()
    try:
        settings = load_settings()
    except Exception as exc:
        _show_startup_error(f"PocketDesk could not load its settings:\n{exc}")
        raise SystemExit(1) from exc
    log_file = _frozen_log_file(settings)
    setup_logging(settings.log_level, log_file)
    LOGGER.info("PocketDesk %s starting on port %d", __version__, settings.port)
    try:
        if args.agent:
            asyncio.run(_run_agent(args.service_host, args.service_port))
        elif args.service:
            asyncio.run(run(settings, service_mode=True))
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
