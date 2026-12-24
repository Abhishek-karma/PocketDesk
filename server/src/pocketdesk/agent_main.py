"""Interactive agent process: IPC client, capture/input dispatch (Windows)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import uuid
from typing import Any

from pocketdesk.agent_pipe import open_agent_connection
from pocketdesk.desktop import detect_desktop_state
from pocketdesk.input.base import Injectors
from pocketdesk.input.factory import build_injectors
from pocketdesk.screen.capture import ScreenError, build_screen_source
from pocketdesk.secure_desktop import (
    ensure_desktop_access,
    has_secure_desktop_access,
)

_DESKTOP_PREFIXES = ("mouse.", "keyboard.", "media.", "screen.")


def _make_dispatch() -> Any:
    try:
        injectors = build_injectors()
    except Exception:  # noqa: BLE001 - keep the agent alive without input
        injectors = Injectors()
    screen_source = build_screen_source()
    captures: dict[str, Any] = {}

    def dispatch(method: str, args: dict[str, Any]) -> object:
        if method.startswith(_DESKTOP_PREFIXES):
            with ensure_desktop_access() as allowed:
                if not allowed:
                    raise ScreenError("secure desktop is not available")
                return _dispatch_desktop(method, args)
        raise ValueError(f"unknown method: {method}")

    def _dispatch_desktop(method: str, args: dict[str, Any]) -> object:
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

    return dispatch


async def run_agent(
    host: str,
    port: int,
    token: str | None = None,
    *,
    prefer_pipe: bool = True,
    heartbeat_interval: float = 2.0,
) -> None:
    """Connect to the service IPC, report desktop state and serve requests."""
    dispatch = _make_dispatch()
    reader, writer = await open_agent_connection(host, port, prefer_pipe=prefer_pipe)
    hello: dict[str, object] = {
        "t": "hello",
        "capabilities": {"secure_desktop": has_secure_desktop_access()},
        "desktop": detect_desktop_state().as_payload(),
    }
    if token is not None:
        hello["token"] = token
    try:
        writer.write((json.dumps(hello) + "\n").encode("utf-8"))
        await writer.drain()
        ack_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
        ack = json.loads(ack_line.decode("utf-8")) if ack_line else {}
    except (TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        raise RuntimeError("agent IPC handshake failed") from exc
    if (
        not isinstance(ack, dict)
        or ack.get("t") != "hello_ack"
        or not ack.get("session")
    ):
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        raise RuntimeError("agent IPC handshake rejected")
    session_handle = str(ack["session"])

    async def send_heartbeat() -> None:
        while True:
            await asyncio.sleep(heartbeat_interval)
            payload = {
                "t": "heartbeat",
                "session": session_handle,
                "desktop": detect_desktop_state().as_payload(),
            }
            writer.write((json.dumps(payload) + "\n").encode("utf-8"))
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
            if not isinstance(message, dict):
                continue
            if message.get("t") != "request":
                continue
            if message.get("session") != session_handle:
                break
            request_id = message.get("id")
            method = str(message.get("method"))
            args = message.get("args") or {}
            try:
                result = await asyncio.to_thread(dispatch, method, args)
                response: dict[str, object] = {
                    "t": "response",
                    "id": request_id,
                    "session": session_handle,
                    "result": result,
                }
            except Exception as exc:  # noqa: BLE001 - report error to service
                response = {
                    "t": "response",
                    "id": request_id,
                    "session": session_handle,
                    "error": str(exc),
                }
            writer.write((json.dumps(response) + "\n").encode("utf-8"))
            await writer.drain()

    requests = asyncio.create_task(handle_requests())
    heartbeats = asyncio.create_task(send_heartbeat())
    try:
        done, pending = await asyncio.wait(
            {requests, heartbeats}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(requests, heartbeats, return_exceptions=True)
        for task in done:
            if task.cancelled():
                continue
            error = task.exception()
            if error is not None:
                raise error
    finally:
        requests.cancel()
        heartbeats.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await asyncio.gather(requests, heartbeats, return_exceptions=True)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
