"""Console-session ``LocalSystem`` worker for ``PocketDeskHelper``.

Zero network sockets, zero TLS/pairing keys, zero file/clipboard/shell ops.
Serves strictly validated requests over ``\\\\.\\pipe\\PocketDeskHelper`` using
separate ``0x01FF``-attached capture and ``SendInput`` threads.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from pocketdesk.desktop import detect_desktop_state
from pocketdesk.helper_capture import HelperCaptureThread
from pocketdesk.helper_input import HelperInputThread
from pocketdesk.helper_pipe import (
    active_console_user_sid,
    close_pipe,
    create_server_pipe,
    is_pipe_closed_error,
    read_pipe_frame,
    verify_client_session,
    wait_for_client,
    write_pipe_frame,
)
from pocketdesk.helper_protocol import (
    PIPE_NAME,
    CaptureReq,
    HelperResponse,
    IpcError,
    PingReq,
    ReleaseAllReq,
    decode_ipc_request,
    encode_ipc_frame,
)
from pocketdesk.secure_desktop import has_secure_desktop_access

LOGGER = logging.getLogger("pocketdesk.helper_worker")


def handle_request(
    raw: bytes,
    capture: HelperCaptureThread,
    injector: HelperInputThread,
) -> HelperResponse:
    """Validate and execute one IPC request without logging sensitive data."""
    try:
        req = decode_ipc_request(raw)
    except IpcError as exc:
        return HelperResponse(ok=False, code="bad_message", error=str(exc))

    if isinstance(req, PingReq):
        state = detect_desktop_state()
        return HelperResponse(
            ok=True, desktop=state.kind.value, session_id=state.session_id
        )

    if isinstance(req, CaptureReq):
        result = capture.capture(req.monitor, req.scale, req.quality, req.with_cursor)
        return HelperResponse(
            ok=result.ok,
            code=result.code,
            error=result.error,
            desktop=result.desktop,
            session_id=result.session_id,
            jpeg_b64=result.jpeg_b64,
            width=result.width,
            height=result.height,
            left=result.left,
            top=result.top,
            monitor_width=result.monitor_width,
            monitor_height=result.monitor_height,
            desktop_width=result.desktop_width,
            desktop_height=result.desktop_height,
            monitors=result.monitors,
        )

    if isinstance(req, ReleaseAllReq):
        injector.release_all()
        return HelperResponse(ok=True)

    ok, err = injector.dispatch(req)
    return HelperResponse(ok=ok, code="" if ok else "not_available", error=err)


def serve_forever(pipe_name: str = PIPE_NAME) -> None:
    """Accept one local console-session client at a time on ``pipe_name``."""
    capture = HelperCaptureThread()
    injector = HelperInputThread()
    LOGGER.info(
        "helper worker started pid=%d secure_access=%s desktop=%s",
        os.getpid(),
        has_secure_desktop_access(),
        detect_desktop_state().kind.value,
    )
    try:
        while True:
            state = detect_desktop_state()
            session_id = state.session_id
            if session_id is None:
                time.sleep(0.5)
                continue
            user_sid = active_console_user_sid(session_id)
            try:
                pipe = create_server_pipe(user_sid, pipe_name)
            except Exception:
                LOGGER.exception("could not create helper pipe")
                time.sleep(1.0)
                continue
            try:
                if not wait_for_client(pipe):
                    continue
                if not verify_client_session(pipe, session_id):
                    LOGGER.warning("rejected pipe client from wrong session")
                    continue
                LOGGER.info("helper pipe client connected (session=%s)", session_id)
                _serve_connection(pipe, capture, injector)
            finally:
                injector.release_all()
                close_pipe(pipe, disconnect=True)
                LOGGER.info("helper pipe client disconnected")
    finally:
        injector.stop()
        capture.stop()


def _serve_connection(
    pipe: Any,
    capture: HelperCaptureThread,
    injector: HelperInputThread,
) -> None:
    while True:
        try:
            raw = read_pipe_frame(pipe)
        except IpcError:
            response = HelperResponse(
                ok=False, code="bad_message", error="invalid frame"
            )
            try:
                write_pipe_frame(pipe, encode_ipc_frame(response))
            except OSError:
                return
            return
        except Exception as exc:  # noqa: BLE001
            if is_pipe_closed_error(exc) or isinstance(exc, OSError):
                return
            LOGGER.debug("pipe read failed: %s", type(exc).__name__)
            return

        response = handle_request(raw, capture, injector)
        try:
            write_pipe_frame(pipe, encode_ipc_frame(response))
        except Exception as exc:  # noqa: BLE001
            if is_pipe_closed_error(exc) or isinstance(exc, OSError):
                return
            LOGGER.debug("pipe write failed: %s", type(exc).__name__)
            return


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            LOGGER.debug("DPI awareness unavailable", exc_info=True)


def main() -> int:
    handlers: list[logging.Handler] = []
    log_dir = (
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "PocketDesk-Helper"
    )
    if log_dir.is_dir():
        try:
            handlers.append(
                RotatingFileHandler(
                    log_dir / "helper_worker.log",
                    maxBytes=1_048_576,
                    backupCount=2,
                    encoding="utf-8",
                )
            )
        except OSError:
            pass
    if not handlers:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    _enable_dpi_awareness()
    serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
