"""LocalSystem agent launcher supervision tests (Linux fakes)."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from pocketdesk.agent_launch import (
    AgentSupervisor,
    active_console_session_id,
    build_agent_command,
)


async def wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


class FakeProcess:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.running = True
        self.terminated = False
        self.closed = False

    def alive(self) -> bool:
        return self.running and not self.terminated

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout_s: float) -> None:
        return None

    def close(self) -> None:
        self.closed = True


def test_build_agent_command_frozen_and_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frozen = tmp_path / "PocketDesk.exe"
    monkeypatch.setattr(sys, "executable", str(frozen))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert build_agent_command() == [str(frozen), "--agent"]

    python = tmp_path / "venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert build_agent_command() == [
        str(python),
        "-m",
        "pocketdesk",
        "--agent",
    ]


def test_build_agent_command_finds_python_under_pywin32_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    # Venv layout: pythonservice.exe sits in the venv root and python.exe in
    # Scripts (pywin32 copies the service host to sys.exec_prefix).
    venv = tmp_path / "venv"
    venv_python = venv / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(venv / "pythonservice.exe"))
    monkeypatch.setattr(sys, "exec_prefix", str(venv))
    monkeypatch.setattr(sys, "prefix", str(venv))
    assert build_agent_command() == [
        str(venv_python),
        "-m",
        "pocketdesk",
        "--agent",
    ]

    # Standard install layout: python.exe sits next to pythonservice.exe.
    system = tmp_path / "python311"
    system.mkdir()
    system_python = system / "python.exe"
    system_python.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(system / "pythonservice.exe"))
    monkeypatch.setattr(sys, "exec_prefix", str(system))
    monkeypatch.setattr(sys, "prefix", str(system))
    assert build_agent_command() == [
        str(system_python),
        "-m",
        "pocketdesk",
        "--agent",
    ]

    # Unknown layout: keep sys.executable as the last resort.
    empty = tmp_path / "empty"
    empty.mkdir()
    service_host = empty / "pythonservice.exe"
    monkeypatch.setattr(sys, "executable", str(service_host))
    monkeypatch.setattr(sys, "exec_prefix", str(empty))
    monkeypatch.setattr(sys, "prefix", str(empty))
    assert build_agent_command() == [
        str(service_host),
        "-m",
        "pocketdesk",
        "--agent",
    ]


def test_active_console_session_id_on_linux() -> None:
    if sys.platform != "win32":
        assert active_console_session_id() == 0


@pytest.mark.asyncio
async def test_supervisor_launches_restarts_on_exit_and_stops() -> None:
    stop = asyncio.Event()
    launched: list[FakeProcess] = []
    sessions: list[int] = []

    def launch(command: list[str], session: int) -> FakeProcess:
        assert command == ["agent"]
        sessions.append(session)
        process = FakeProcess(len(launched) + 1)
        launched.append(process)
        return process

    supervisor = AgentSupervisor(
        command=["agent"],
        launch=launch,
        active_session=lambda: 1,
        stop=stop,
        retry_delay=0.01,
        poll_interval=0.01,
    )
    task = asyncio.create_task(supervisor.run())
    await wait_until(lambda: len(launched) == 1)
    assert supervisor.session == 1
    launched[0].running = False
    await wait_until(lambda: len(launched) == 2)
    assert launched[0].terminated and launched[0].closed
    stop.set()
    await asyncio.wait_for(task, timeout=2.0)
    assert launched[1].terminated and launched[1].closed
    assert len(sessions) == 2


@pytest.mark.asyncio
async def test_supervisor_waits_for_active_session_and_retries() -> None:
    stop = asyncio.Event()
    state = {"session": 0, "fail": True}
    launched: list[FakeProcess] = []
    attempts: list[int] = []

    def launch(command: list[str], session: int) -> FakeProcess:
        attempts.append(session)
        if state["fail"]:
            state["fail"] = False
            raise OSError("launch failed")
        process = FakeProcess(len(launched) + 1)
        launched.append(process)
        return process

    supervisor = AgentSupervisor(
        command=["agent"],
        launch=launch,
        active_session=lambda: state["session"],
        stop=stop,
        retry_delay=0.01,
        poll_interval=0.01,
    )
    task = asyncio.create_task(supervisor.run())
    try:
        await asyncio.sleep(0.05)
        assert attempts == []
        state["session"] = 2
        await wait_until(lambda: len(attempts) == 2)
        await wait_until(lambda: len(launched) == 1)
        assert attempts == [2, 2]
    finally:
        stop.set()
        await asyncio.wait_for(task, timeout=2.0)
    assert launched[0].terminated


@pytest.mark.asyncio
async def test_supervisor_restarts_agent_when_session_changes() -> None:
    stop = asyncio.Event()
    state = {"session": 1}
    launched: list[FakeProcess] = []
    sessions: list[int] = []

    def launch(command: list[str], session: int) -> FakeProcess:
        sessions.append(session)
        process = FakeProcess(len(launched) + 1)
        launched.append(process)
        return process

    supervisor = AgentSupervisor(
        command=["agent"],
        launch=launch,
        active_session=lambda: state["session"],
        stop=stop,
        retry_delay=0.01,
        poll_interval=0.01,
    )
    task = asyncio.create_task(supervisor.run())
    try:
        await wait_until(lambda: len(launched) == 1)
        state["session"] = 3
        await wait_until(lambda: len(launched) == 2)
        assert sessions == [1, 3]
        assert launched[0].terminated and launched[0].closed
        assert supervisor.session == 3
    finally:
        stop.set()
        await asyncio.wait_for(task, timeout=2.0)
    assert launched[1].terminated and launched[1].closed
