"""Smoke test for the console entry point."""

from __future__ import annotations

import logging

import pytest

from pocketdesk.__main__ import main


def test_main_logs_startup(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep caplog's handler in place instead of letting basicConfig(force=True) remove it.
    monkeypatch.setattr("pocketdesk.__main__.setup_logging", lambda level: None)
    with caplog.at_level(logging.INFO, logger="pocketdesk"):
        main()
    assert "skeleton ready" in caplog.text
    assert "8765" in caplog.text
