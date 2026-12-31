"""Tests for the Windows pywebview desktop window bridge and local web assets."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from pocketdesk.config import Settings
from pocketdesk.ui.gui import (
    Gui,
    WindowApi,
    WindowInfo,
    build_settings_rows,
    has_webview2_runtime,
    qr_data_uri,
    web_asset_dir,
)
from pocketdesk.ui.tray import DEVICE_PERMISSIONS


def _snapshot(
    *,
    paused: bool = False,
    allow_system: bool = False,
    paired: tuple[object, ...] = (),
    connected: tuple[object, ...] = (),
    pairing_code: str = "",
) -> SimpleNamespace:
    return SimpleNamespace(
        paused=paused,
        allow_system_actions=allow_system,
        paired=paired,
        connected=connected,
        pairing_code=pairing_code,
    )


def _actions(log: list[tuple[object, ...]]) -> SimpleNamespace:
    return SimpleNamespace(
        show_qr=lambda: log.append(("show_qr",)),
        show_pair_code=lambda: log.append(("show_pair_code",)),
        disconnect=lambda digest: log.append(("disconnect", digest)),
        revoke=lambda digest: log.append(("revoke", digest)),
        revoke_all=lambda: log.append(("revoke_all",)),
        set_allow_system=lambda enabled: log.append(("set_allow_system", enabled)),
        set_permission=lambda digest, perm, enabled: (
            log.append(("set_permission", digest, perm, enabled)) or True
        ),
        pause=lambda: log.append(("pause",)),
        resume=lambda: log.append(("resume",)),
        panic=lambda: log.append(("panic",)),
        quit=lambda: log.append(("quit",)),
    )


def test_window_assets_exist_with_csp_and_no_remote_urls() -> None:
    asset_dir = web_asset_dir()
    html = (asset_dir / "index.html").read_text(encoding="utf-8")
    css = (asset_dir / "app.css").read_text(encoding="utf-8")
    theme = (asset_dir / "theme.css").read_text(encoding="utf-8")
    js = (asset_dir / "app.js").read_text(encoding="utf-8")

    assert "Content-Security-Policy" in html
    assert "default-src 'self'" in html
    assert "http://" not in html and "https://" not in html
    assert "http://" not in css and "https://" not in css
    assert "http://" not in theme and "https://" not in theme
    assert "innerHTML" not in js
    assert "#2563eb" in theme.lower()
    assert "#8ab4f8" in theme.lower()
    assert "prefers-color-scheme: dark" in theme


def test_window_api_states_qr_and_actions(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[tuple[object, ...]] = []
    record = SimpleNamespace(
        hash="d1",
        device="Pixel 8",
        last_seen=1_700_000_000.0,
        permissions=("input.pointer", "clipboard.text"),
    )
    client = SimpleNamespace(
        digest="d1",
        device="Pixel 8",
        streaming=False,
        presenting=True,
        last_activity=10.0,
    )
    snap = _snapshot(
        allow_system=True,
        paired=(record,),
        connected=(client,),
        pairing_code="482917",
    )
    settings = Settings(config_dir=tmp_path)
    info = WindowInfo(
        address="192.168.1.14:8765",
        cert_fp_short="a1b2 c3d4 … 9e0f",
        qr_url="https://192.168.1.14:8765/?code=482917&fp=" + "0" * 64,
        settings_rows=build_settings_rows(settings),
    )
    api = WindowApi(lambda: snap, _actions(calls), "ctrl+alt+shift+p", lambda: info)

    caplog.set_level(logging.DEBUG)
    state = api.get_state()
    assert state["status_kind"] == "presenting"
    assert state["status_label"] == "Presenting: Pixel 8"
    assert state["allow_system_actions"] is True
    assert state["pairing_code"] == "482917"
    assert state["qr_data_uri"].startswith("data:image/png;base64,")
    assert len(state["connected"]) == 1
    assert len(state["devices"]) == 1
    assert len(state["devices"][0]["permissions"]) == len(DEVICE_PERMISSIONS)
    assert "482917" not in caplog.text

    assert api.new_pairing_code() is True
    assert api.disconnect("d1") is True
    assert api.revoke("d1") is True
    assert api.revoke_all() is True
    assert api.set_permission("d1", "screen.view", True) is True
    assert api.set_permission("d1", "invalid.perm", True) is False
    assert api.set_allow_system(False) is True
    assert api.toggle_pause() is True
    assert api.stop_all() is True
    assert any(row["label"] == "Panic hotkey" for row in api.get_settings())
    assert calls == [
        ("show_pair_code",),
        ("disconnect", "d1"),
        ("revoke", "d1"),
        ("revoke_all",),
        ("set_permission", "d1", "screen.view", True),
        ("set_allow_system", False),
        ("pause",),
        ("panic",),
    ]


def test_window_api_start_with_windows() -> None:
    from pocketdesk.startup import StartupStatus

    enabled = [False]

    def get_status() -> StartupStatus:
        return StartupStatus(supported=True, enabled=enabled[0], note="After sign-in.")

    def set_status(value: bool) -> StartupStatus:
        enabled[0] = value
        return StartupStatus(supported=True, enabled=value, note="After sign-in.")

    api = WindowApi(
        lambda: _snapshot(),
        _actions([]),
        startup_status=get_status,
        startup_setter=set_status,
    )
    state = api.get_state()
    assert state["start_with_windows_supported"] is True
    assert state["start_with_windows"] is False
    assert state["start_with_windows_note"] == "After sign-in."
    assert api.set_start_with_windows(True) is True
    assert api.get_state()["start_with_windows"] is True
    assert api.set_start_with_windows(False) is True
    assert api.get_state()["start_with_windows"] is False


def test_window_api_paused_hides_qr_and_resumes() -> None:
    calls: list[tuple[object, ...]] = []
    snap = _snapshot(paused=True)
    info = WindowInfo(qr_url="https://192.168.1.14:8765/?code=123456&fp=" + "0" * 64)
    api = WindowApi(lambda: snap, _actions(calls), info_provider=lambda: info)

    state = api.get_state()
    assert state["status_kind"] == "paused"
    assert state["qr_data_uri"] == ""
    api.toggle_pause()
    assert calls == [("resume",)]


def test_window_api_snapshot_failure_returns_unavailable() -> None:
    def boom() -> None:
        raise RuntimeError("boom")

    api = WindowApi(boom, _actions([]), hotkey="ctrl+alt+shift+p")
    state = api.get_state()
    assert state["status_kind"] == "unavailable"
    assert state["devices"] == []


def test_webview2_check_and_gui_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert has_webview2_runtime() is False
    gui = Gui(lambda: _snapshot(), _actions([]))
    assert gui.start() is False
    assert gui.run_blocking() is False
    assert qr_data_uri("") == ""


def test_run_blocking_returns_false_if_stopped_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    fake_webview = SimpleNamespace(
        create_window=lambda *a, **kw: calls.append("create_window"),
        start=lambda *a, **kw: calls.append("start"),
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr("pocketdesk.ui.gui.has_webview2_runtime", lambda: True)
    monkeypatch.setitem(sys.modules, "webview", fake_webview)

    gui = Gui(lambda: _snapshot(), _actions([]))
    gui.stop()
    assert gui.run_blocking() is False
    assert calls == []


def test_window_api_multi_device_rename_and_updates(tmp_path: Path) -> None:
    from pocketdesk.updater import UpdateCheckResult

    calls: list[tuple[object, ...]] = []
    actions = _actions(calls)
    actions.rename_device = lambda digest, name: (
        calls.append(("rename_device", digest, name)) or True
    )
    c1 = SimpleNamespace(
        digest="d1",
        device="Pixel 8",
        streaming=False,
        presenting=False,
        last_activity=20.0,
    )
    c2 = SimpleNamespace(
        digest="d2",
        device="Galaxy S24",
        streaming=False,
        presenting=False,
        last_activity=10.0,
    )
    snap = _snapshot(connected=(c1, c2))
    pending = UpdateCheckResult(
        status="update_available",
        current_version="0.1.3",
        latest_version="0.1.4",
        asset_name="PocketDesk-0.1.4-Setup.exe",
        asset_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/PocketDesk-0.1.4-Setup.exe",
        checksum_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/SHA256SUMS.txt",
        message="Update available",
    )
    fake_file = tmp_path / "PocketDesk-0.1.4-Setup.exe"
    fake_file.write_bytes(b"ok")

    api = WindowApi(
        lambda: snap,
        actions,
        update_checker=lambda _cur: pending,
        update_downloader=lambda _info: fake_file,
        update_launcher=lambda path, is_installer=True: (
            calls.append(("launch", path.name, is_installer)) or "launched"
        ),
        quit_scheduler=lambda fn: fn(),
    )

    state = api.get_state()
    assert state["status_label"] == "Controlled by Pixel 8 (+1)"
    assert [d["name"] for d in state["connected"]] == ["Pixel 8", "Galaxy S24"]
    assert state["current_version"]

    assert api.rename_device("d1", "Work Pixel") is True
    assert api.download_update()["status"] == "error"
    assert api.install_update()["status"] == "error"

    checked = api.check_for_updates()
    assert checked["status"] == "update_available"
    assert api.download_update()["status"] == "ready"
    assert api.install_update()["status"] == "launched"
    assert calls == [
        ("rename_device", "d1", "Work Pixel"),
        ("launch", "PocketDesk-0.1.4-Setup.exe", True),
        ("quit",),
    ]


def test_window_api_portable_update_does_not_quit(tmp_path: Path) -> None:
    from pocketdesk.updater import UpdateCheckResult

    calls: list[tuple[object, ...]] = []
    pending = UpdateCheckResult(
        status="update_available",
        current_version="0.1.4",
        latest_version="0.1.5",
        asset_name="PocketDesk.exe",
        asset_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.5/PocketDesk.exe",
        checksum_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.5/SHA256SUMS.txt",
        message="Update available",
    )
    fake_file = tmp_path / "PocketDesk.exe"
    fake_file.write_bytes(b"ok")
    api = WindowApi(
        lambda: _snapshot(),
        _actions(calls),
        update_checker=lambda _cur: pending,
        update_downloader=lambda _info: fake_file,
        update_launcher=lambda path, is_installer=False: (
            calls.append(("open", path.name, is_installer)) or "opened_folder"
        ),
        quit_scheduler=lambda fn: fn(),
    )
    assert api.check_for_updates()["status"] == "update_available"
    assert api.download_update()["status"] == "ready"
    assert api.install_update()["status"] == "opened_folder"
    assert calls == [("open", "PocketDesk.exe", False)]
