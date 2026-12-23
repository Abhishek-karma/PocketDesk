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


async def _run_agent(host: str, port: int, token: str | None = None) -> None:
    import base64
    import json
    import uuid

    from pocketdesk.input.base import Injectors
    from pocketdesk.input.factory import build_injectors
    from pocketdesk.screen.capture import ScreenError, build_screen_source

    try:
        injectors = build_injectors()
    except Exception:  # noqa: BLE001
        injectors = Injectors()
    screen_source = build_screen_source()
    captures: dict[str, Any] = {}

    from typing import Any

    def dispatch(method: str, args: dict[str, Any]) -> object:
        if method == "mouse.move":
            injectors.mouse.move(int(args["dx"]), int(args["dy"]))
            return None
        if method == "mouse.click":
            injectors.mouse.click(str(args["button"]), int(args.get("count", 1)))
            return None
        if method == "mouse.down":
            injectors.mouse.down(str(args["button"]))
            return None
        if method == "mouse.up":
            injectors.mouse.up(str(args["button"]))
            return None
        if method == "mouse.scroll":
            injectors.mouse.scroll(int(args["dx"]), int(args["dy"]))
            return None
        if method == "mouse.zoom":
            injectors.mouse.zoom(int(args["steps"]))
            return None
        if method == "mouse.tap_abs":
            injectors.mouse.tap_abs(
                float(args["x"]),
                float(args["y"]),
                str(args["button"]),
                args.get("rect"),
            )
            return None
        if method == "mouse.pointer_abs":
            injectors.mouse.pointer_abs(
                str(args["action"]),
                float(args["x"]),
                float(args["y"]),
                str(args["button"]),
                args["rect"],
            )
            return None
        if method == "keyboard.type_text":
            injectors.keyboard.type_text(str(args["text"]))
            return None
        if method == "keyboard.key":
            injectors.keyboard.key(str(args["name"]), str(args["action"]))
            return None
        if method == "keyboard.hotkey":
            injectors.keyboard.hotkey(list(args["keys"]))
            return None
        if method == "media.media":
            injectors.media.media(str(args["action"]))
            return None
        if method == "media.present":
            injectors.media.present(str(args["action"]))
            return None
        if method == "media.system":
            injectors.media.system(str(args["action"]))
            return None
        if method == "screen.grab":
            if screen_source is None:
                raise ScreenError("screen capture is unavailable")
            assert screen_source is not None
            raw = screen_source.grab(
                int(args["monitor"]), bool(args.get("with_cursor", True))
            )
            handle = str(uuid.uuid4())
            captures[handle] = raw
            return {
                "handle": handle,
                "width": raw.width,
                "height": raw.height,
                "left": raw.left,
                "top": raw.top,
                "monitor_width": raw.monitor_width,
                "monitor_height": raw.monitor_height,
                "desktop_width": raw.desktop_width,
                "desktop_height": raw.desktop_height,
                "monitors": raw.monitors,
                "cursor": list(raw.cursor) if raw.cursor is not None else None,
            }
        if method == "screen.encode":
            raw = captures.pop(str(args["handle"]), None)
            if raw is None or screen_source is None:
                raise ScreenError("screen capture is unavailable")
            assert screen_source is not None
            frame = screen_source.encode(
                raw, float(args["scale"]), int(args["quality"])
            )
            return {
                "jpeg": base64.b64encode(frame.jpeg).decode("ascii"),
                "width": frame.width,
                "height": frame.height,
                "left": frame.left,
                "top": frame.top,
                "monitor_width": frame.monitor_width,
                "monitor_height": frame.monitor_height,
                "desktop_width": frame.desktop_width,
                "desktop_height": frame.desktop_height,
                "monitors": frame.monitors,
            }
        raise ValueError(f"unknown method: {method}")

    reader, writer = await asyncio.open_connection(host, port)
    import json as _json

    hello = {"t": "hello"}
    if token is not None:
        hello["token"] = token
    writer.write((_json.dumps(hello) + "\n").encode("utf-8"))
    await writer.drain()

    async def send_heartbeat() -> None:
        while True:
            await asyncio.sleep(2.0)
            writer.write(b'{"t":"heartbeat"}\n')
            await writer.drain()

    async def handle_requests() -> None:
        while True:
            line = await reader.readline()
            if not line:
                break
            try:
                message = json.loads(line.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if message.get("t") != "request":
                continue
            request_id = message.get("id")
            method = str(message.get("method"))
            args = message.get("args") or {}
            try:
                result = await asyncio.to_thread(dispatch, method, args)
                response = {"t": "response", "id": request_id, "result": result}
            except Exception as exc:  # noqa: BLE001
                response = {"t": "response", "id": request_id, "error": str(exc)}
            writer.write((json.dumps(response) + "\n").encode("utf-8"))
            await writer.drain()

    try:
        await asyncio.gather(handle_requests(), send_heartbeat())
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


async def _monitor_desktop(server: PocketDeskServer) -> None:
    while True:
        if not getattr(server, "service_mode", False):
            await server.ws_server.refresh_desktop()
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
    )
    desktop_task = asyncio.create_task(_monitor_desktop(server))
    tray = None
    hotkey = None
    if not service_mode:
        tray = Tray(server.snapshot, actions, settings.panic_hotkey)
        server.set_notifier(tray.notify)
        server.set_file_notifier(tray.notify_file)
        server.set_approval_notifier(tray.notify_approval)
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
        if relay_runner is not None:
            await relay_runner.cleanup()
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
    parser.add_argument("--relay", action="store_true")
    parser.add_argument("--relay-port", type=int, default=8767)
    parser.add_argument("--relay-url", default="")
    parser.add_argument("--relay-cert", default="")
    parser.add_argument("--relay-key", default="")
    parser.add_argument("--relay-public-url", default="")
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
            token = None
            try:
                from pocketdesk.agent_ipc import agent_token_path

                token_path = agent_token_path(settings)
                if token_path.exists():
                    token = token_path.read_text(encoding="utf-8").strip()
            except OSError:
                token = None
            asyncio.run(_run_agent(args.service_host, args.service_port, token))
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
