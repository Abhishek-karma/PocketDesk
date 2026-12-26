"""Smoke tests for the entry point and frozen-build error path."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from pocketdesk import __version__
from pocketdesk.__main__ import _frozen_log_file, main
from pocketdesk.config import Settings


async def _noop(settings: object, **kwargs: object) -> None:
    return None


def test_main_logs_startup(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep caplog's handler in place instead of letting basicConfig(force=True) remove it.
    monkeypatch.setattr(
        "pocketdesk.__main__.setup_logging",
        lambda level, log_file=None: None,
    )
    monkeypatch.setattr("pocketdesk.__main__._already_running", lambda: False)
    monkeypatch.setattr("pocketdesk.__main__.has_webview2_runtime", lambda: False)
    monkeypatch.setattr(
        "pocketdesk.__main__.show_webview2_missing_dialog", lambda: None
    )
    monkeypatch.setattr("pocketdesk.__main__.run", _noop)
    with caplog.at_level(logging.INFO, logger="pocketdesk"):
        main()
    assert "starting on port 8765" in caplog.text


def test_frozen_log_file_only_in_pyinstaller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(config_dir=tmp_path)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert _frozen_log_file(settings) is None
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert _frozen_log_file(settings) == tmp_path / "logs" / "pocketdesk.log"


def test_windows_version_metadata_tracks_package() -> None:
    metadata = (
        Path(__file__).resolve().parents[2] / "packaging" / "version_info.txt"
    ).read_text(encoding="utf-8")
    assert f'StringStruct("FileVersion", "{__version__}")' in metadata
    assert f'StringStruct("ProductVersion", "{__version__}")' in metadata


def test_gui_start_falls_back_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from pocketdesk.ui.gui import Gui

    monkeypatch.setattr(sys, "platform", "linux")
    gui = Gui(lambda: None, object())
    assert gui.start() is False
    gui.stop()


def test_startup_error_is_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[str] = []

    def fail(settings: object, **kwargs: object) -> None:
        raise OSError("port already in use")

    monkeypatch.setattr("pocketdesk.__main__._already_running", lambda: False)
    monkeypatch.setattr("pocketdesk.__main__.has_webview2_runtime", lambda: False)
    monkeypatch.setattr(
        "pocketdesk.__main__.show_webview2_missing_dialog", lambda: None
    )
    monkeypatch.setattr("pocketdesk.__main__.run", fail)
    monkeypatch.setattr("pocketdesk.__main__._show_startup_error", errors.append)
    with pytest.raises(SystemExit):
        main()
    assert errors
    assert "port already in use" in errors[0]
    assert "tray icon" in errors[0]
