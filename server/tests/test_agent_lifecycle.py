"""Agent IPC handshake, transport fallback and LocalSystem supervision tests."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from pocketdesk import agent_ipc, agent_main
from pocketdesk.agent_ipc import AgentIPCServer
from pocketdesk.agent_pipe import (
    NamedPipeListener,
    default_pipe_name,
    pipe_security_sddl,
)
from pocketdesk.app import PocketDeskServer
from pocketdesk.config import Settings
from pocketdesk.desktop import DesktopKind, DesktopState
from pocketdesk.transport.discovery import Discovery


class FakeAgentHost:
    def __init__(self) -> None:
        self.registered: list[tuple[DesktopState | None, bool]] = []
        self.unregistered = 0
        self.states: list[dict[str, object]] = []
        self.agent_session: Any = None

    async def register_agent(
        self, desktop: DesktopState | None = None, secure_supported: bool = False
    ) -> None:
        self.registered.append((desktop, secure_supported))

    async def unregister_agent(self) -> None:
        self.unregistered += 1

    async def on_agent_desktop_state(self, payload: object) -> None:
        if isinstance(payload, dict):
            self.states.append(payload)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def wait_until(predicate: Any, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


def test_pipe_security_descriptor_allows_only_system_and_admins() -> None:
    sddl = pipe_security_sddl()
    assert sddl == "O:SYG:SYD:P(A;;GA;;;SY)(A;;GA;;;BA)"
    assert "D:P" in sddl
    for sid in ("WD", "AU", "BU", "IU", "SU"):
        assert f";;;{sid})" not in sddl
    assert default_pipe_name().startswith("\\\\.\\pipe\\")


@pytest.mark.asyncio
async def test_named_pipe_listener_requires_windows() -> None:
    async def handler(_reader: Any, _writer: Any) -> None:
        return None

    listener = NamedPipeListener(default_pipe_name(), handler)
    if sys.platform != "win32":
        with pytest.raises(RuntimeError, match="Windows"):
            await listener.start()


class FakePipeListener:
    def __init__(self, name: str, handler: Any) -> None:
        self.name = name
        self.handler = handler
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


@pytest.mark.asyncio
async def test_service_prefers_named_pipe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_ipc, "use_named_pipe", lambda: True)
    created: list[FakePipeListener] = []

    def make_listener(name: str, handler: Any) -> FakePipeListener:
        listener = FakePipeListener(name, handler)
        created.append(listener)
        return listener

    monkeypatch.setattr(agent_ipc, "_make_pipe_listener", make_listener)
    host = FakeAgentHost()
    server = AgentIPCServer(
        host, port=0, token="tok", pipe_name=r"\\.\pipe\PocketDeskTest"
    )
    await server.start()
    try:
        assert server.transport == "pipe"
        assert server._site is None
        assert len(created) == 1
        assert created[0].started is True
        assert created[0].name == r"\\.\pipe\PocketDeskTest"
    finally:
        await server.stop()
    assert created[0].stopped is True


@pytest.mark.asyncio
async def test_pipe_failure_falls_back_to_token_protected_loopback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(agent_ipc, "use_named_pipe", lambda: True)

    class BrokenListener:
        def __init__(self, name: str, handler: Any) -> None:
            self.name = name
            self.handler = handler

        async def start(self) -> None:
            raise OSError("pipe busy")

        async def stop(self) -> None:
            return None

    monkeypatch.setattr(agent_ipc, "_make_pipe_listener", BrokenListener)
    host = FakeAgentHost()
    server = AgentIPCServer(host, port=0, token="secret")
    await server.start()
    try:
        assert server.transport == "tcp"
        assert server._site is not None
        port = server._site.sockets[0].getsockname()[1]
        _reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b'{"t":"hello","token":"wrong"}\n')
        await writer.drain()
        reply = json.loads(
            (await asyncio.wait_for(_reader.readline(), timeout=2.0)).decode()
        )
        assert reply == {"t": "error", "code": "unauthorized"}
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        assert host.registered == []
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_service_token_file_is_owner_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    monkeypatch.setattr(Discovery, "start", lambda self: None)
    if sys.platform == "win32":
        monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    settings = Settings(
        config_dir=tmp_path,
        port=0,
        server_name="TEST-PC",
        pairing_global_rate_per_min=1000,
    )
    instance = PocketDeskServer(
        settings,
        service_mode=True,
        screen_source=None,
        agent_ipc_port=_free_port(),
        web_dir=Path(__file__).parents[1] / "web",
    )
    await instance.start()
    try:
        from pocketdesk.agent_ipc import agent_token_path

        token_path = agent_token_path(instance.settings)
        assert token_path.read_text(encoding="utf-8").strip() == (
            instance.agent_ipc_token
        )
        if sys.platform == "win32":
            principal = (
                f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"
            )
            result = await asyncio.to_thread(
                subprocess.run,
                ["icacls", str(token_path)],
                capture_output=True,
                text=True,
                check=True,
            )
            entry = next(
                line for line in result.stdout.splitlines() if token_path.name in line
            )
            assert entry.split(token_path.name, 1)[1].strip() == f"{principal}:(F)"
        else:
            assert token_path.stat().st_mode & 0o077 == 0
    finally:
        await instance.stop()


@pytest.mark.asyncio
async def test_agent_handshake_heartbeat_requests_and_reconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desktop = {"state": DesktopState(DesktopKind.ACTIVE, "Default")}
    dispatch_calls: list[tuple[str, dict[str, Any]]] = []

    def dispatch(method: str, args: dict[str, Any]) -> object:
        dispatch_calls.append((method, args))
        return {"ok": True}

    monkeypatch.setattr(agent_main, "_make_dispatch", lambda: dispatch)
    monkeypatch.setattr(agent_main, "detect_desktop_state", lambda: desktop["state"])
    monkeypatch.setattr(agent_main, "has_secure_desktop_access", lambda: True)

    host = FakeAgentHost()
    server = AgentIPCServer(host, port=0, token="agent-token", prefer_pipe=False)
    await server.start()
    assert server._site is not None
    port = server._site.sockets[0].getsockname()[1]
    first = asyncio.create_task(
        agent_main.run_agent(
            "127.0.0.1", port, "agent-token", prefer_pipe=False, heartbeat_interval=0.02
        )
    )
    try:
        await wait_until(lambda: len(host.registered) == 1)
        expected = DesktopState(DesktopKind.ACTIVE, "Default")
        assert host.registered[0] == (expected, True)
        assert server.session is not None
        result = await server.session.call(
            "mouse.move", {"dx": 5, "dy": 0}, timeout=2.0
        )
        assert result == {"ok": True}
        assert dispatch_calls == [("mouse.move", {"dx": 5, "dy": 0})]

        desktop["state"] = DesktopState(DesktopKind.LOCKED, "Winlogon")
        await wait_until(
            lambda: any(state.get("kind") == "locked" for state in host.states)
        )

        with pytest.raises(RuntimeError, match="rejected"):
            await agent_main.run_agent(
                "127.0.0.1",
                port,
                "agent-token",
                prefer_pipe=False,
                heartbeat_interval=0.02,
            )
        assert len(host.registered) == 1
        assert host.unregistered == 0

        await server.stop()
        await wait_until(lambda: host.unregistered == 1)
        await asyncio.wait_for(first, timeout=2.0)
    finally:
        first.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await first
        await server.stop()

    # A new agent can register after the previous connection is gone.
    host2 = FakeAgentHost()
    server2 = AgentIPCServer(host2, port=0, token="agent-token", prefer_pipe=False)
    await server2.start()
    assert server2._site is not None
    port2 = server2._site.sockets[0].getsockname()[1]
    second = asyncio.create_task(
        agent_main.run_agent(
            "127.0.0.1",
            port2,
            "agent-token",
            prefer_pipe=False,
            heartbeat_interval=0.02,
        )
    )
    try:
        await wait_until(lambda: len(host2.registered) == 1)
        assert host2.unregistered == 0
    finally:
        second.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await second
        await server2.stop()


@pytest.mark.asyncio
async def test_agent_rejects_wrong_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_main, "_make_dispatch", lambda: lambda m, a: None)
    monkeypatch.setattr(agent_main, "detect_desktop_state", lambda: DesktopState())
    monkeypatch.setattr(agent_main, "has_secure_desktop_access", lambda: False)
    host = FakeAgentHost()
    server = AgentIPCServer(host, port=0, token="right", prefer_pipe=False)
    await server.start()
    assert server._site is not None
    port = server._site.sockets[0].getsockname()[1]
    try:
        with pytest.raises(RuntimeError, match="rejected"):
            await agent_main.run_agent(
                "127.0.0.1", port, "wrong", prefer_pipe=False, heartbeat_interval=0.02
            )
        assert host.registered == []
    finally:
        await server.stop()
