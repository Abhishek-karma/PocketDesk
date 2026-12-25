"""Headless Chrome smoke test for the PocketDesk web client.

Starts an in-process server with a fake screen source, pairs through the real
pairing page, and drives the UI over Chrome DevTools Protocol.

    cd server && .venv/Scripts/python.exe tools/web_smoke.py

Requires Chrome/Chromium (set CHROME_PATH if it is not in a standard location).
Never moves the real cursor or sends real OS input.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import aiohttp
from PIL import Image

from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.input.base import Injectors
from pocketdesk.screen.capture import CapturedFrame, MonitorError, RawCapture
from pocketdesk.transport.discovery import Discovery

ROOT = Path(__file__).resolve().parents[1]


class FakeScreen:
    def __init__(self) -> None:
        self.tick = 0

    def grab(self, monitor: int, with_cursor: bool = True) -> RawCapture:
        if monitor != 1:
            raise MonitorError("monitor out of range")
        self.tick += 1
        width, height = 320, 180
        value = 30 if self.tick % 2 else 220
        bgra = bytes([value, 90, 170, 255]) * (width * height)
        return RawCapture(
            bgra=bgra,
            width=width,
            height=height,
            left=0,
            top=0,
            monitor_width=width,
            monitor_height=height,
            desktop_width=width,
            desktop_height=height,
            monitors=1,
            cursor=(10, 10),
        )

    def encode(self, raw: RawCapture, scale: float, quality: int) -> CapturedFrame:
        image = Image.frombuffer(
            "RGB", (raw.width, raw.height), raw.bgra, "raw", "BGRX", 0, 1
        )
        width = max(1, round(raw.width * scale))
        height = max(1, round(raw.height * scale))
        image = image.resize((width, height), Image.Resampling.BOX)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=int(quality), subsampling=2)
        return CapturedFrame(
            jpeg=buffer.getvalue(),
            width=width,
            height=height,
            left=raw.left,
            top=raw.top,
            monitor_width=raw.monitor_width,
            monitor_height=raw.monitor_height,
            desktop_width=raw.desktop_width,
            desktop_height=raw.desktop_height,
            monitors=raw.monitors,
        )

    def close(self) -> None:
        pass


def chrome_path() -> Path:
    candidates = [
        os.environ.get("CHROME_PATH"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return Path(candidate)
    raise RuntimeError("Chrome/Chromium not found; set CHROME_PATH")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class CDP:
    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self.ws = ws
        self.next_id = 0
        self.pending: dict[int, asyncio.Future[dict[str, object]]] = {}
        self.events: list[dict[str, object]] = []
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for message in self.ws:
            if message.type is not aiohttp.WSMsgType.TEXT:
                continue
            payload = json.loads(message.data)
            if "id" in payload:
                self.pending.pop(payload["id"]).set_result(payload)
            else:
                self.events.append(payload)

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object]:
        self.next_id += 1
        request_id = self.next_id
        future: asyncio.Future[dict[str, object]] = (
            asyncio.get_running_loop().create_future()
        )
        self.pending[request_id] = future
        await self.ws.send_str(
            json.dumps({"id": request_id, "method": method, "params": params or {}})
        )
        response = await asyncio.wait_for(future, timeout=20)
        if "error" in response:
            raise RuntimeError(f"CDP {method} failed: {response['error']}")
        return dict(response.get("result", {}))  # type: ignore[arg-type]

    async def eval(self, expression: str) -> object:
        result = await self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        if "exceptionDetails" in result:
            raise AssertionError(f"JS exception: {result['exceptionDetails']}")
        return result["result"].get("value")  # type: ignore[union-attr]

    async def wait(self, expression: str, timeout: float = 8.0) -> object:
        deadline = time.monotonic() + timeout
        last: object = None
        while time.monotonic() < deadline:
            last = await self.eval(expression)
            if last:
                return last
            await asyncio.sleep(0.05)
        raise AssertionError(f"timed out waiting for {expression!r} (last={last!r})")


INJECTED = r"""
window.__sent = [];
window.__errors = [];
const OrigWS = window.WebSocket;
window.WebSocket = class extends OrigWS {
  constructor(...args) {
    super(...args);
    const send = this.send.bind(this);
    this.send = (data) => {
      if (typeof data === "string") {
        try { window.__sent.push(JSON.parse(data)); } catch (error) {}
      }
      return send(data);
    };
  }
};
window.addEventListener("error", (event) =>
  window.__errors.push(String(event.message || event.error))
);
window.addEventListener("unhandledrejection", (event) =>
  window.__errors.push(String(event.reason))
);
const originalError = console.error.bind(console);
console.error = (...args) => {
  window.__errors.push(args.map(String).join(" "));
  originalError(...args);
};
window.__touchList = (target, points) =>
  points.map((p, index) => new Touch({
    identifier: p.id ?? index + 1,
    target,
    clientX: p.x,
    clientY: p.y,
    pageX: p.x,
    pageY: p.y,
    screenX: p.x,
    screenY: p.y,
    radiusX: 1,
    radiusY: 1,
    rotationAngle: 0,
    force: 1,
  }));
window.__fireTouch = (type, points, changedPoints) => {
  const target = document.getElementById("screenViewport");
  const touches = window.__touchList(target, points);
  const changed = window.__touchList(target, changedPoints ?? points);
  target.dispatchEvent(new TouchEvent(type, {
    bubbles: true,
    cancelable: true,
    touches,
    targetTouches: touches,
    changedTouches: changed,
  }));
};
"""


async def run() -> None:
    temp = tempfile.TemporaryDirectory(prefix="pocketdesk-web-")
    root = Path(temp.name)
    Discovery.start = lambda self: None  # type: ignore[method-assign]
    Discovery.stop = lambda self: None  # type: ignore[method-assign]
    settings = Settings(
        config_dir=root / "config",
        port=0,
        server_name="WEB-SMOKE",
        pairing_global_rate_per_min=1000,
        max_file_size_bytes=10 * 1024 * 1024,
    )
    server = PocketDeskServer(
        settings,
        injectors=Injectors(),
        web_dir=ROOT / "web",
        screen_source=FakeScreen(),
        received_dir=root / "Received",
    )
    server.addresses = ["192.168.1.50"]
    server.show_qr = lambda: None  # type: ignore[method-assign]
    await server.start()
    code = server.pairing.current_code()
    fingerprint = server.tls.fingerprint  # type: ignore[union-attr]
    pair_url = f"https://127.0.0.1:{server.port}/?code={code}&fp={fingerprint}"

    profile = root / "chrome"
    debug_port = free_port()
    chrome = subprocess.Popen(  # noqa: ASYNC220 - short-lived polled process
        [
            str(chrome_path()),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--ignore-certificate-errors",
            f"--remote-debugging-port={debug_port}",
            f"--user-data-dir={profile}",
            "--window-size=420,900",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        async with aiohttp.ClientSession() as http:
            target = None
            for _ in range(100):
                try:
                    async with http.get(
                        f"http://127.0.0.1:{debug_port}/json/list"
                    ) as response:
                        targets = await response.json()
                    target = next(t for t in targets if t["type"] == "page")
                    break
                except Exception:  # noqa: BLE001 - Chrome may still be starting
                    await asyncio.sleep(0.1)
            assert target is not None, "Chrome page target did not appear"
            ws_url = target["webSocketDebuggerUrl"].replace("localhost", "127.0.0.1")
            async with http.ws_connect(ws_url, max_msg_size=0) as ws:
                cdp = CDP(ws)
                await cdp.send("Page.enable")
                await cdp.send("Runtime.enable")
                await cdp.send(
                    "Page.addScriptToEvaluateOnNewDocument", {"source": INJECTED}
                )
                await cdp.send("Page.navigate", {"url": pair_url})
                await cdp.wait("document.readyState === 'complete'")
                await cdp.wait(
                    "typeof ScreenView === 'function' && typeof ScrollRail === 'function'"
                )
                assert (
                    await cdp.eval(
                        "document.getElementById('fingerprint').textContent.trim()"
                    )
                    == fingerprint
                )
                await cdp.eval(
                    "(() => { const cb = document.getElementById('verified');"
                    " cb.checked = true; cb.dispatchEvent(new Event('change', {bubbles:true}));"
                    " document.getElementById('pairButton').click(); })()"
                )
                await cdp.wait(
                    "document.getElementById('connection').textContent.includes('connected')"
                )
                await cdp.wait(
                    "window.__sent.some(m => m.t === 'hello') && "
                    "document.getElementById('screenButton').hidden === false"
                )
                print("PASS pair + hello + caps")

                # Scroll rail: relative drag and bounded fling (regression for 1000x bug).
                await cdp.eval("window.__sent.length = 0")
                await cdp.eval(
                    "(() => { const rail = document.getElementById('scrollRail');"
                    " const r = rail.getBoundingClientRect();"
                    " const opts = (y, buttons) => ({bubbles:true, cancelable:true,"
                    " pointerId:1, pointerType:'touch', isPrimary:true, button:0, buttons,"
                    " clientX:r.left+r.width/2, clientY:y});"
                    " window.__railFire = (type, y, buttons) =>"
                    " rail.dispatchEvent(new PointerEvent(type, opts(y, buttons)));"
                    " window.__railRect = r; })()"
                )
                await cdp.eval(
                    "(() => { const r = window.__railRect;"
                    " window.__railFire('pointerdown', r.top+40, 1); })()"
                )
                for step in range(1, 6):
                    await asyncio.sleep(0.016)
                    current_y = 40 + step * 12
                    await cdp.eval(
                        f"window.__railFire('pointermove', window.__railRect.top + {current_y}, 1)"
                    )
                await cdp.eval(
                    "window.__railFire('pointerup', window.__railRect.top + 100, 0)"
                )
                await asyncio.sleep(0.2)
                await cdp.eval(
                    "window.__railFire('pointerdown', window.__railRect.top + 80, 1);"
                    " window.__railFire('pointerup', window.__railRect.top + 80, 0);"
                )
                await asyncio.sleep(0.05)
                rail_state = await cdp.eval(
                    "(() => ({scrolls: window.__sent.filter(m => m.t === 'scroll'),"
                    " moves: window.__sent.filter(m => m.t === 'move').length}))()"
                )
                assert rail_state["moves"] == 0  # type: ignore[index]
                assert rail_state["scrolls"], "rail sent no scroll"  # type: ignore[index]
                assert all(m["dy"] < 0 for m in rail_state["scrolls"])  # type: ignore[index]
                assert sum(-m["dy"] for m in rail_state["scrolls"]) < 100  # type: ignore[index]
                print("PASS scroll rail (drag + bounded fling)")

                # Screen share + frames.
                await cdp.eval("window.__sent.length = 0")
                await cdp.eval("document.getElementById('screenButton').click()")
                await cdp.wait(
                    "document.getElementById('screenViewport').hidden === false && "
                    "document.getElementById('screenCanvas').width > 0",
                    timeout=10,
                )
                start = await cdp.eval(
                    "window.__sent.find(m => m.t === 'screen_start')"
                )
                assert start == {
                    "t": "screen_start",
                    "fps": 15,
                    "quality": 60,
                    "scale": 0.5,
                    "monitor": 1,
                }
                print("PASS screen_start + frames")

                # Preset switching.
                await cdp.eval(
                    "(() => { const sel = document.getElementById('screenPreset');"
                    " sel.value = 'sharp'; sel.dispatchEvent(new Event('change', {bubbles:true})); })()"
                )
                await cdp.wait(
                    "window.__sent.some(m => m.t === 'screen_update' && m.fps === 20 && "
                    "m.quality === 80 && m.scale === 0.75)"
                )
                assert (
                    await cdp.eval("localStorage.getItem('pocketdesk.screenPreset')")
                    == "sharp"
                )
                await cdp.eval(
                    "(() => { const sel = document.getElementById('screenPreset');"
                    " sel.value = 'balanced'; sel.dispatchEvent(new Event('change', {bubbles:true})); })()"
                )
                await asyncio.sleep(0.1)
                print("PASS quality presets")

                center = await cdp.eval(
                    "(() => { const r = document.getElementById('screenCanvas').getBoundingClientRect();"
                    " return {x: r.left + r.width/2, y: r.top + r.height/2, w: r.width, h: r.height}; })()"
                )
                cx, cy = center["x"], center["y"]  # type: ignore[index]

                # Tap.
                await cdp.eval("window.__sent.length = 0")
                await cdp.eval(
                    f"window.__fireTouch('touchstart', [{{id:1,x:{cx},y:{cy}}}]);"
                    f" window.__fireTouch('touchend', [], [{{id:1,x:{cx},y:{cy}}}]);"
                )
                await cdp.wait(
                    "window.__sent.some(m => m.t === 'tap_abs' && m.b === 'left')"
                )
                tap = await cdp.eval("window.__sent.find(m => m.t === 'tap_abs')")
                assert abs(tap["x"] - 0.5) < 0.05 and abs(tap["y"] - 0.5) < 0.05  # type: ignore[index]
                print("PASS screen tap")

                # Drag -> pointer_abs down/move/up.
                await cdp.eval("window.__sent.length = 0")
                await cdp.eval(
                    f"window.__fireTouch('touchstart', [{{id:1,x:{cx - 30},y:{cy}}}]);"
                    f" window.__fireTouch('touchmove', [{{id:1,x:{cx},y:{cy + 10}}}]);"
                    f" window.__fireTouch('touchmove', [{{id:1,x:{cx + 20},y:{cy + 25}}}]);"
                    f" window.__fireTouch('touchend', [], [{{id:1,x:{cx + 20},y:{cy + 25}}}]);"
                )
                await cdp.wait(
                    "window.__sent.filter(m => m.t === 'pointer_abs').length >= 3"
                )
                actions = await cdp.eval(
                    "window.__sent.filter(m => m.t === 'pointer_abs').map(m => m.a)"
                )
                assert (
                    actions[0] == "down" and actions[-1] == "up" and "move" in actions
                )
                print("PASS screen drag")

                # Two-finger tap -> right click.
                await cdp.eval("window.__sent.length = 0")
                await cdp.eval(
                    f"window.__fireTouch('touchstart', [{{id:1,x:{cx - 20},y:{cy}}}, {{id:2,x:{cx + 20},y:{cy}}}]);"
                    f" window.__fireTouch('touchend', [], [{{id:1,x:{cx - 20},y:{cy}}}, {{id:2,x:{cx + 20},y:{cy}}}]);"
                )
                await cdp.wait(
                    "window.__sent.some(m => m.t === 'tap_abs' && m.b === 'right')"
                )
                print("PASS two-finger tap")

                # Two-finger drag -> scroll, no pointer_abs.
                await cdp.eval("window.__sent.length = 0")
                for step in range(1, 5):
                    dy = step * 10
                    await cdp.eval(
                        f"(window.__twoStarted ? 0 : (window.__fireTouch('touchstart',"
                        f" [{{id:1,x:{cx - 20},y:{cy - 20}}}, {{id:2,x:{cx + 20},y:{cy - 20}}}]), window.__twoStarted = true));"
                        f" window.__fireTouch('touchmove', [{{id:1,x:{cx - 20},y:{cy - 20 + dy}}},"
                        f" {{id:2,x:{cx + 20},y:{cy - 20 + dy}}}]);"
                    )
                await cdp.eval(
                    "window.__twoStarted = false; window.__fireTouch('touchend', [],"
                    f" [{{id:1,x:{cx - 20},y:{cy + 20}}}, {{id:2,x:{cx + 20},y:{cy + 20}}}]);"
                )
                await asyncio.sleep(0.05)
                two = await cdp.eval(
                    "(() => ({scrolls: window.__sent.filter(m => m.t === 'scroll'),"
                    " pointers: window.__sent.filter(m => m.t === 'pointer_abs').length}))()"
                )
                assert two["pointers"] == 0  # type: ignore[index]
                assert two["scrolls"] and all(m["dy"] < 0 for m in two["scrolls"])  # type: ignore[index]
                print("PASS two-finger scroll")

                # Pinch -> local zoom accumulates correctly; Fit resets.
                await cdp.eval(
                    f"window.__fireTouch('touchstart', [{{id:1,x:{cx - 50},y:{cy}}}, {{id:2,x:{cx + 50},y:{cy}}}]);"
                    f" window.__fireTouch('touchmove', [{{id:1,x:{cx - 72},y:{cy}}}, {{id:2,x:{cx + 72},y:{cy}}}]);"
                    f" window.__fireTouch('touchmove', [{{id:1,x:{cx - 90},y:{cy}}}, {{id:2,x:{cx + 90},y:{cy}}}]);"
                    f" window.__fireTouch('touchend', [], [{{id:1,x:{cx - 90},y:{cy}}}, {{id:2,x:{cx + 90},y:{cy}}}]);"
                )
                zoom = await cdp.eval("screenView.zoom")
                assert zoom > 1.5, f"pinch zoom did not accumulate: {zoom}"
                await cdp.eval("document.getElementById('screenReset').click()")
                assert (
                    await cdp.eval(
                        "document.getElementById('screenCanvas').style.transform"
                    )
                    == "translate(0px, 0px) scale(1)"
                )
                print("PASS pinch zoom + fit")

                # Precision loupe appears on touch and hides on lift.
                await cdp.eval("document.getElementById('screenLoupe').click()")
                await cdp.wait(
                    "document.getElementById('screenPrecisionLoupe').checked === true"
                )
                await cdp.eval(
                    f"window.__fireTouch('touchstart', [{{id:1,x:{cx},y:{cy}}}]);"
                )
                await cdp.wait(
                    "document.getElementById('screenLoupeBox').hidden === false"
                )
                await cdp.eval(
                    f"window.__fireTouch('touchend', [], [{{id:1,x:{cx},y:{cy}}}]);"
                )
                await cdp.wait(
                    "document.getElementById('screenLoupeBox').hidden === true"
                )
                await cdp.eval("document.getElementById('screenLoupe').click()")
                print("PASS precision loupe")

                # Stats overlay.
                await cdp.eval("document.getElementById('screenStatsButton').click()")
                await cdp.wait(
                    "document.getElementById('screenStats').hidden === false && "
                    "document.getElementById('screenStats').textContent.includes('fps')",
                    timeout=5,
                )
                print("PASS stats overlay")

                # View mode pans locally and sends no control messages.
                await cdp.eval("document.getElementById('screenMode').click()")
                await cdp.eval("window.__sent.length = 0")
                await cdp.eval(
                    f"window.__fireTouch('touchstart', [{{id:1,x:{cx},y:{cy}}}]);"
                    f" window.__fireTouch('touchmove', [{{id:1,x:{cx + 30},y:{cy + 20}}}]);"
                    f" window.__fireTouch('touchend', [], [{{id:1,x:{cx + 30},y:{cy + 20}}}]);"
                )
                await asyncio.sleep(0.05)
                view_sent = await cdp.eval(
                    "window.__sent.filter(m => ['tap_abs','pointer_abs','scroll',"
                    "'move','click','down','up','zoom'].includes(m.t))"
                )
                assert view_sent == [], f"view mode sent {view_sent}"
                assert (
                    await cdp.eval(
                        "document.getElementById('screenCanvas').style.transform"
                    )
                    != "translate(0px, 0px) scale(1)"
                )
                await cdp.eval("document.getElementById('screenReset').click()")
                await cdp.eval("document.getElementById('screenMode').click()")
                print("PASS view mode + fit")

                # Background pauses with screen_stop and resumes on visibility.
                await cdp.eval("window.__sent.length = 0; window.__hidden = true;")
                await cdp.eval(
                    "Object.defineProperty(document, 'hidden', {configurable:true,"
                    " get: () => window.__hidden}); document.dispatchEvent(new Event('visibilitychange'));"
                )
                await cdp.wait("window.__sent.some(m => m.t === 'screen_stop')")
                assert await cdp.eval("screenView.active") is False
                await cdp.eval(
                    "window.__sent.length = 0; window.__hidden = false;"
                    " document.dispatchEvent(new Event('visibilitychange'));"
                )
                await cdp.wait("window.__sent.some(m => m.t === 'screen_start')")
                await cdp.wait(
                    "document.getElementById('screenButton').textContent.trim() === 'Stop sharing'"
                )
                print("PASS background pause + resume")

                # Late screen_info after Stop must not reactivate the viewer.
                await cdp.eval("document.getElementById('screenButton').click()")
                await cdp.wait(
                    "document.getElementById('screenButton').textContent.trim() === 'Share screen'"
                )
                assert (
                    await cdp.eval(
                        "screenView.handleInfo({w:1280,h:720,sw:640,sh:360,mx:0,my:0,"
                        "mw:1280,mh:720,monitors:1}); screenView.active"
                    )
                    is False
                )
                print("PASS late screen_info ignored")

                # Reconnect auto-resume only when previously active; manual stop stays stopped.
                await cdp.eval("document.getElementById('screenButton').click()")
                await cdp.wait(
                    "document.getElementById('screenButton').textContent.trim() === 'Stop sharing'"
                )
                await cdp.eval("window.__sent.length = 0; screenView.disconnect();")
                assert await cdp.eval("screenView.active") is False
                await cdp.eval(
                    "window.__sent.length = 0; screenView.resumeAfterReconnectIfActive();"
                )
                await cdp.wait("window.__sent.some(m => m.t === 'screen_start')")
                await cdp.eval("document.getElementById('screenButton').click()")
                await cdp.wait(
                    "document.getElementById('screenButton').textContent.trim() === 'Share screen'"
                )
                await cdp.eval(
                    "window.__sent.length = 0; screenView.disconnect();"
                    " screenView.resumeAfterReconnectIfActive();"
                )
                await asyncio.sleep(0.2)
                assert (
                    await cdp.eval(
                        "window.__sent.filter(m => m.t === 'screen_start').length"
                    )
                    == 0
                )
                print("PASS reconnect auto-resume / manual stop")

                errors = await cdp.eval("window.__errors")
                exceptions = [
                    event
                    for event in cdp.events
                    if event.get("method") == "Runtime.exceptionThrown"
                ]
                assert not errors, f"page errors: {errors}"
                assert not exceptions, f"runtime exceptions: {exceptions}"
                print("PASS no page/js errors")
    finally:
        chrome.terminate()
        try:
            chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            chrome.kill()
        await server.stop()
        temp.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except AssertionError as error:
        import traceback

        traceback.print_exc()
        print(f"FAIL: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print("WEB SMOKE PASSED")
