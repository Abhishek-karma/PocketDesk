"""Unit tests for the Step 2 secure-desktop proof modules (cross-platform)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from pocketdesk.agent_launch import AgentSupervisor
from pocketdesk.desktop import DesktopKind, desktop_kind_from_name
from pocketdesk.proof_worker import (
    LOG_FILENAME,
    RESULT_FILENAME,
    TRIGGER_FILENAME,
    compute_frame_stats,
    parse_trigger,
    run_once,
)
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


def test_frame_stats_detects_black_and_non_black() -> None:
    black = compute_frame_stats(bytes(4 * 16), 4, 4)
    assert black["is_black"] is True
    assert black["mean_luma"] == 0.0

    white = compute_frame_stats(bytes([255, 255, 255, 255] * 16), 4, 4)
    assert white["is_black"] is False
    assert white["mean_luma"] > 250.0


def test_parse_trigger_validates_bounds_and_action() -> None:
    assert parse_trigger(
        {"action": "capture_and_click", "delay_s": 5, "click_x": 0.5, "click_y": 0.25}
    ) == (5.0, 0.5, 0.25)

    with pytest.raises(ValueError, match="unsupported proof action"):
        parse_trigger({"action": "shell"})
    with pytest.raises(ValueError, match="delay_s"):
        parse_trigger({"action": "capture_and_click", "delay_s": 999})
    with pytest.raises(ValueError, match="click_x"):
        parse_trigger({"action": "capture_and_click", "click_x": 1.5})


def test_run_once_consumes_trigger_and_never_saves_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "pocketdesk.secure_dir._windows_owner_sid", lambda _p: "S-1-5-18"
    )
    monkeypatch.setattr(
        "pocketdesk.secure_dir._apply_windows_protected_acl", lambda _p: None
    )
    proof_dir = ensure_secure_dir(tmp_path / "proof")
    trigger = proof_dir / TRIGGER_FILENAME
    trigger.write_text(
        json.dumps(
            {
                "action": "capture_and_click",
                "delay_s": 0,
                "click_x": 0.5,
                "click_y": 0.5,
            }
        ),
        encoding="utf-8",
    )

    def fake_op(click_x: float, click_y: float, out: dict[str, object]) -> None:
        out.update(
            {
                "ok": True,
                "desktop_before": {"kind": "locked", "name": "Winlogon"},
                "capture": {"width": 100, "height": 50, "is_black": False},
                "click": {"x_norm": click_x, "y_norm": click_y, "x_px": 50, "y_px": 25},
            }
        )

    monkeypatch.setattr("pocketdesk.proof_worker._capture_and_click_thread", fake_op)
    result = run_once(proof_dir)
    assert result is not None
    assert result["ok"] is True
    assert result["image_saved"] is False
    assert not trigger.exists()
    assert (proof_dir / RESULT_FILENAME).is_file()
    files = {p.name for p in proof_dir.iterdir()}
    assert files <= {RESULT_FILENAME, LOG_FILENAME}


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
        command=["python", "-m", "pocketdesk.proof_worker"],
        launch=lambda _cmd, sid: (launched.append(sid), FakeProc(sid))[1],
        active_session=next_session,
        stop=stop,
        retry_delay=0.01,
        poll_interval=0.01,
    )
    await supervisor.run()
    assert launched == [1, 2]
    assert terminated == [1, 2]
