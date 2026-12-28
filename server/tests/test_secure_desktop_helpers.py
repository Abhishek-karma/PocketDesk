"""Cross-platform unit tests for secure-desktop helper support modules."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pocketdesk.agent_launch import AgentSupervisor
from pocketdesk.desktop import DesktopKind, desktop_kind_from_name
from pocketdesk.secure_dir import (
    SecureDirError,
    ensure_secure_dir,
    is_reparse_point,
    verify_secure_file,
)


def test_desktop_kind_classification() -> None:
    assert desktop_kind_from_name(None) is DesktopKind.NONE
    assert desktop_kind_from_name("") is DesktopKind.NONE
    assert desktop_kind_from_name("Default") is DesktopKind.ACTIVE
    assert desktop_kind_from_name("default") is DesktopKind.ACTIVE
    assert (
        desktop_kind_from_name("Winlogon", signed_in=True, consent_running=False)
        is DesktopKind.LOCKED
    )
    assert (
        desktop_kind_from_name("Winlogon", signed_in=False, consent_running=False)
        is DesktopKind.SIGN_IN
    )
    assert (
        desktop_kind_from_name("Winlogon", signed_in=True, consent_running=True)
        is DesktopKind.UAC
    )
    assert (
        desktop_kind_from_name("OtherSecure", signed_in=True, consent_running=False)
        is DesktopKind.SECURE
    )


def test_secure_dir_rejects_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("symlink creation requires admin or Developer Mode on Windows")
        raise

    monkeypatch.setattr(
        "pocketdesk.secure_dir._windows_owner_sid", lambda _p: "S-1-5-18"
    )
    monkeypatch.setattr(
        "pocketdesk.secure_dir._apply_windows_protected_acl", lambda _p: None
    )
    assert is_reparse_point(link) is True
    with pytest.raises(SecureDirError, match="symlink/junction"):
        ensure_secure_dir(link)

    target = tmp_path / "protected"
    ensure_secure_dir(target)
    assert target.is_dir()

    file_link = target / "run_once.json"
    real_file = tmp_path / "outside.json"
    real_file.write_text("{}", encoding="utf-8")
    file_link.symlink_to(real_file)
    with pytest.raises(SecureDirError, match="symlink/junction"):
        verify_secure_file(file_link)


async def test_agent_supervisor_restarts_on_session_change() -> None:
    launched: list[int] = []
    terminated: list[int] = []

    class FakeProc:
        def __init__(self, sid: int) -> None:
            self.sid = sid
            self._alive = True

        def alive(self) -> bool:
            return self._alive

        def terminate(self) -> None:
            self._alive = False
            terminated.append(self.sid)

        def wait(self, timeout_s: float) -> None:
            return None

        def close(self) -> None:
            return None

    sessions = iter([1, 1, 2, 2])
    stop = asyncio.Event()

    def next_session() -> int:
        try:
            return next(sessions)
        except StopIteration:
            stop.set()
            return 2

    supervisor = AgentSupervisor(
        command=["python", "-m", "pocketdesk.helper_worker"],
        launch=lambda _cmd, sid: (launched.append(sid), FakeProc(sid))[1],
        active_session=next_session,
        stop=stop,
        retry_delay=0.01,
        poll_interval=0.01,
    )
    await supervisor.run()
    assert launched == [1, 2]
    assert terminated == [1, 2]
