"""Packaged EXE smoke test: TLS web assets, auth gate, log hygiene and GUI.

Usage (from the repo root, using the server venv Python):

    server\\.venv\\Scripts\\python.exe packaging\\smoke_exe.py

Launches dist/PocketDesk.exe with a throwaway config dir and port, verifies
that the bundled web client/assets are served over TLS, that a bad-token hello
is rejected with 4401, that the native status window appears and its Quit
button stops the server cleanly, and that the rotating log is written without
secrets. It never sends input to the OS and never pairs a real device.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXE = ROOT / "dist" / "PocketDesk.exe"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def find_gui_window() -> int:
    if sys.platform != "win32":
        return 0
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = ctypes.c_void_p
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    return int(user32.FindWindowW("PocketDeskGuiWindow", None) or 0)


def click_gui_quit(hwnd: int) -> bool:
    """Find the child Quit button and send BM_CLICK."""
    if sys.platform != "win32" or not hwnd:
        return False
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowExW.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
    ]
    user32.SendMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.SendMessageW.restype = ctypes.c_long
    button = user32.FindWindowExW(hwnd, None, "Button", "Quit")
    if not button:
        return False
    user32.SendMessageW(button, 0x00F5, 0, 0)  # BM_CLICK
    return True


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


async def run(exe: Path) -> None:
    if not exe.exists():
        raise SystemExit(f"missing {exe}; build with packaging/build_windows.ps1")
    port = free_port()
    with tempfile.TemporaryDirectory(
        prefix="pocketdesk-exe-smoke-", ignore_cleanup_errors=True
    ) as temp:
        root = Path(temp)
        config_dir = root / "config"
        env = os.environ.copy()
        env.update(
            {
                "POCKETDESK_CONFIG_DIR": str(config_dir),
                "POCKETDESK_PORT": str(port),
                "POCKETDESK_PAIRING_GLOBAL_RATE_PER_MIN": "1000",
                "POCKETDESK_LOG_LEVEL": "INFO",
            }
        )
        process = subprocess.Popen(  # noqa: ASYNC220 - short-lived polled process
            [str(exe)],
            cwd=temp,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            base = f"https://127.0.0.1:{port}"
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as client:
                deadline = time.monotonic() + 40
                ready = False
                body = ""
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise AssertionError(
                            f"PocketDesk.exe exited early with {process.returncode}"
                        )
                    try:
                        async with client.get(base + "/", ssl=False) as response:
                            body = await response.text()
                        if response.status == 200 and "PocketDesk" in body:
                            ready = True
                            break
                    except Exception:  # noqa: BLE001 - port not open yet
                        await asyncio.sleep(0.2)
                assert ready, "packaged web client did not become reachable"
                print("PASS packaged EXE serves bundled web client")

                assets = sorted(
                    set(re.findall(r'(?:src|href)="/([^"]+)"', body))
                )
                assert len(assets) >= 12, assets
                for name in assets:
                    async with client.get(base + f"/{name}", ssl=False) as response:
                        assert response.status == 200, name
                        await response.read()
                for marker in (
                    "screenStatsButton",
                    "screenToolbar",
                    "scrollRail",
                    "screen_gestures.js",
                    "style-panels.css",
                ):
                    assert marker in body, marker
                print(f"PASS {len(assets)} bundled assets")

                async with client.ws_connect(base + "/ws", ssl=False) as ws:
                    await ws.send_str(
                        json.dumps(
                            {
                                "t": "hello",
                                "v": 1,
                                "token": "invalid-token",
                                "device": "Smoke",
                            }
                        )
                    )
                    reply: dict[str, object] | None = None
                    close_code = None
                    for _ in range(4):
                        message = await asyncio.wait_for(ws.receive(), timeout=5)
                        if message.type is aiohttp.WSMsgType.TEXT:
                            payload = json.loads(message.data)
                            if payload.get("t") == "error":
                                reply = payload
                                break
                        elif message.type is aiohttp.WSMsgType.CLOSE:
                            close_code = message.data
                            break
                    assert reply is not None and reply.get("code") == "auth_failed", reply
                    if close_code is None:
                        close = await asyncio.wait_for(ws.receive(), timeout=5)
                        close_code = close.data
                    assert close_code == 4401, close_code
                print("PASS packaged WSS auth gate (4401)")

            cert = config_dir / "cert.pem"
            key = config_dir / "key.pem"
            log = config_dir / "logs" / "pocketdesk.log"
            assert cert.exists() and key.exists() and log.exists()
            log_text = ""
            for _ in range(120):
                log_text = log.read_text(encoding="utf-8", errors="replace")
                if "server listening" in log_text:
                    break
                await asyncio.sleep(0.1)
            assert "server listening" in log_text, log_text
            for forbidden in ("invalid-token", "POCKETDESK_TOKEN", "token=", "code="):
                assert forbidden not in log_text, forbidden
            print("PASS packaged config/cert/log hygiene")

            if sys.platform == "win32":
                hwnd = 0
                for _ in range(50):
                    hwnd = find_gui_window()
                    if hwnd:
                        break
                    await asyncio.sleep(0.1)
                assert hwnd, "native PocketDesk status window was not found"
                clicked = False
                for _ in range(100):
                    if click_gui_quit(hwnd):
                        clicked = True
                        break
                    await asyncio.sleep(0.05)
                assert clicked, "Quit button was not found"
                for _ in range(50):
                    if process.poll() is not None:
                        break
                    await asyncio.sleep(0.1)
                assert process.poll() is not None, "Quit did not stop the server"
                log_text = log.read_text(encoding="utf-8", errors="replace")
                assert "PocketDesk stopped" in log_text
                print("PASS native status window + Quit")
            print("PACKAGED SMOKE PASSED")
        finally:
            kill_tree(process)


def main() -> None:
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_EXE
    asyncio.run(run(exe))


if __name__ == "__main__":
    main()
