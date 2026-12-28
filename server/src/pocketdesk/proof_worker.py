"""Minimal Step 2 proof worker: one lock-screen capture and one mouse click.

Started inside the active console session by ``PocketDeskHelperProof``.
Adds NO network listener, accepts NO network commands, and NEVER writes screen
images, keystrokes, or clipboard text to disk or logs.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from pocketdesk.desktop import DesktopKind, detect_desktop_state
from pocketdesk.secure_desktop import (
    InputDesktopAttachment,
    has_secure_desktop_access,
)
from pocketdesk.secure_dir import (
    SecureDirError,
    ensure_secure_dir,
    verify_secure_file,
)

LOGGER = logging.getLogger("pocketdesk.proof_worker")

TRIGGER_FILENAME = "run_once.json"
RESULT_FILENAME = "proof_result.json"
LOG_FILENAME = "proof.log"

_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79


def compute_frame_stats(bgra: bytes, width: int, height: int) -> dict[str, Any]:
    """Compute non-sensitive luminance stats in memory (image is discarded)."""
    if width <= 0 or height <= 0 or len(bgra) < 4:
        return {
            "width": width,
            "height": height,
            "byte_count": len(bgra),
            "mean_luma": 0.0,
            "non_black_ratio": 0.0,
            "is_black": True,
        }
    total_pixels = width * height
    # Sample evenly so a 4K frame stays fast on CPU without copying buffers.
    stride_pixels = max(1, total_pixels // 20000)
    samples = 0
    non_black = 0
    luma_sum = 0.0
    max_offset = min(len(bgra) - 3, total_pixels * 4)
    for offset in range(0, max_offset, stride_pixels * 4):
        b = bgra[offset]
        g = bgra[offset + 1]
        r = bgra[offset + 2]
        luma = 0.114 * b + 0.587 * g + 0.299 * r
        luma_sum += luma
        if luma > 4.0:
            non_black += 1
        samples += 1
    mean_luma = luma_sum / samples if samples else 0.0
    ratio = non_black / samples if samples else 0.0
    return {
        "width": width,
        "height": height,
        "byte_count": len(bgra),
        "samples": samples,
        "mean_luma": round(mean_luma, 2),
        "non_black_ratio": round(ratio, 4),
        "is_black": ratio < 0.01,
    }


def parse_trigger(payload: object) -> tuple[float, float, float]:
    """Validate and return ``(delay_s, click_x, click_y)`` from trigger JSON."""
    if not isinstance(payload, dict):
        raise TypeError("trigger must be a JSON object")
    if payload.get("action") != "capture_and_click":
        raise ValueError("unsupported proof action")
    delay_s = float(payload.get("delay_s", 10.0))
    click_x = float(payload.get("click_x", 0.5))
    click_y = float(payload.get("click_y", 0.5))
    if not (0.0 <= delay_s <= 120.0):
        raise ValueError("delay_s must be between 0 and 120")
    if not (0.0 <= click_x <= 1.0) or not (0.0 <= click_y <= 1.0):
        raise ValueError("click_x and click_y must be between 0.0 and 1.0")
    return delay_s, click_x, click_y


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            LOGGER.debug("DPI awareness unavailable", exc_info=True)


def _send_absolute_left_click(
    monitor: dict[str, int], click_x: float, click_y: float
) -> tuple[int, int]:
    """Inject one left click on the currently attached desktop via SendInput."""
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

    class _InputUnion(ctypes.Union):
        _fields_ = [("mi", _MouseInput)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", _InputUnion)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.SendInput.argtypes = [
        wintypes.UINT,
        ctypes.POINTER(_Input),
        ctypes.c_int,
    ]
    user32.SendInput.restype = wintypes.UINT

    v_left = int(user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
    v_top = int(user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
    v_w = max(1, int(user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)))
    v_h = max(1, int(user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)))

    px = int(monitor["left"] + monitor["width"] * click_x)
    py = int(monitor["top"] + monitor["height"] * click_y)
    norm_x = int(max(0, min(65535, ((px - v_left) * 65535) // max(1, v_w - 1))))
    norm_y = int(max(0, min(65535, ((py - v_top) * 65535) // max(1, v_h - 1))))

    move_flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
    events = (_Input * 3)()
    events[0].type = _INPUT_MOUSE
    events[0].union.mi = _MouseInput(norm_x, norm_y, 0, move_flags, 0, 0)
    events[1].type = _INPUT_MOUSE
    events[1].union.mi = _MouseInput(
        norm_x, norm_y, 0, move_flags | _MOUSEEVENTF_LEFTDOWN, 0, 0
    )
    events[2].type = _INPUT_MOUSE
    events[2].union.mi = _MouseInput(
        norm_x, norm_y, 0, move_flags | _MOUSEEVENTF_LEFTUP, 0, 0
    )
    sent = int(user32.SendInput(3, events, ctypes.sizeof(_Input)))
    if sent != 3:
        err = ctypes.get_last_error()
        raise OSError(err, f"SendInput sent {sent}/3 events (winerror={err})")
    return px, py


def _process_has_ui_access() -> bool:
    """Return True if the current process token has TokenUIAccess set."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
    ):
        return False
    try:
        value = wintypes.DWORD()
        needed = wintypes.DWORD()
        if not advapi32.GetTokenInformation(
            token, 26, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(needed)
        ):
            return False
        return bool(value.value)
    finally:
        kernel32.CloseHandle(token)


def _input_click_thread(
    monitor: dict[str, int],
    click_x: float,
    click_y: float,
    is_secure: bool,
    out: dict[str, Any],
) -> None:
    """Inject one left click on a clean thread never touched by mss/GDI."""
    attached = False
    attachment = InputDesktopAttachment()
    try:
        if is_secure:
            attachment.__enter__()
            attached = True
        t1 = time.monotonic()
        px, py = _send_absolute_left_click(monitor, click_x, click_y)
        out["click_ms"] = round((time.monotonic() - t1) * 1000.0, 2)
        out["click"] = {
            "x_norm": click_x,
            "y_norm": click_y,
            "x_px": px,
            "y_px": py,
        }
        out["ok"] = True
    except Exception as exc:  # noqa: BLE001 - report diagnostic for admin proof
        out["ok"] = False
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if attached:
            attachment.__exit__(None, None, None)


def _capture_and_click_thread(
    click_x: float, click_y: float, out: dict[str, Any]
) -> None:
    """Run capture and click on separate clean threads for Winlogon access."""
    state = detect_desktop_state()
    out["desktop_before"] = state.as_payload()
    out["has_secure_access"] = has_secure_desktop_access()
    out["ui_access"] = _process_has_ui_access()
    attached = False
    attachment = InputDesktopAttachment()
    monitor: dict[str, int] | None = None
    try:
        if state.kind is DesktopKind.NONE:
            raise RuntimeError("no active console desktop")
        if state.is_secure:
            if not out["has_secure_access"]:
                raise PermissionError("process lacks LocalSystem console access")
            attachment.__enter__()
            attached = True
        out["attached_to_secure_desktop"] = attached

        import mss

        t0 = time.monotonic()
        with mss.mss() as sct:
            monitor = dict(sct.monitors[1])
            shot = sct.grab(monitor)
            stats = compute_frame_stats(shot.bgra, shot.width, shot.height)
        out["capture_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
        out["capture"] = stats
    except Exception as exc:  # noqa: BLE001 - report diagnostic for admin proof
        out["ok"] = False
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if attached:
            attachment.__exit__(None, None, None)

    if monitor is not None and "error" not in out:
        click_thread = threading.Thread(
            target=_input_click_thread,
            args=(monitor, click_x, click_y, state.is_secure, out),
            name="proof-input-op",
        )
        click_thread.start()
        click_thread.join(timeout=10.0)
        if click_thread.is_alive():
            out["ok"] = False
            out["error"] = "TimeoutError: proof click exceeded 10s"
    out["desktop_after"] = detect_desktop_state().as_payload()


def _write_result(proof_dir: Path, payload: dict[str, Any]) -> None:
    target = proof_dir / RESULT_FILENAME
    tmp = proof_dir / f"{RESULT_FILENAME}.tmp"
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def run_once(proof_dir: Path) -> dict[str, Any] | None:
    """Consume ``run_once.json`` if present, run one capture+click, save result."""
    trigger_path = proof_dir / TRIGGER_FILENAME
    if not trigger_path.exists():
        return None
    verify_secure_file(trigger_path)
    raw_text = trigger_path.read_text(encoding="utf-8-sig")
    trigger_path.unlink(missing_ok=True)
    delay_s, click_x, click_y = parse_trigger(json.loads(raw_text))
    LOGGER.info(
        "proof trigger accepted (delay=%.1fs target=(%.2f, %.2f))",
        delay_s,
        click_x,
        click_y,
    )
    if delay_s > 0:
        time.sleep(delay_s)
    result: dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ok": False,
        "image_saved": False,
    }
    worker = threading.Thread(
        target=_capture_and_click_thread,
        args=(click_x, click_y, result),
        name="proof-desktop-op",
    )
    worker.start()
    worker.join(timeout=30.0)
    if worker.is_alive():
        result["ok"] = False
        result["error"] = "TimeoutError: proof capture/click exceeded 30s"
    _write_result(proof_dir, result)
    LOGGER.info(
        "proof finished ok=%s desktop=%s is_black=%s",
        result.get("ok"),
        (result.get("desktop_before") or {}).get("kind"),
        (result.get("capture") or {}).get("is_black"),
    )
    return result


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m pocketdesk.proof_worker <proof_dir>", file=sys.stderr)
        return 2
    proof_dir = ensure_secure_dir(Path(args[0]))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(proof_dir / LOG_FILENAME, encoding="utf-8")],
        force=True,
    )
    _enable_dpi_awareness()
    LOGGER.info(
        "proof worker started pid=%d secure_access=%s desktop=%s",
        os.getpid(),
        has_secure_desktop_access(),
        detect_desktop_state().kind.value,
    )
    while True:
        try:
            run_once(proof_dir)
        except (
            SecureDirError,
            TypeError,
            ValueError,
            OSError,
            json.JSONDecodeError,
        ) as exc:
            LOGGER.warning("proof trigger rejected: %s", exc)
            _write_result(
                proof_dir,
                {
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "ok": False,
                    "image_saved": False,
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
        time.sleep(0.5)


if __name__ == "__main__":
    raise SystemExit(main())
