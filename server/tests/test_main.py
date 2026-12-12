"""Smoke test for the console entry point."""

from __future__ import annotations

import logging

import pytest

from pocketdesk.__main__ import main


async def _noop(settings: object) -> None:
    return None


def test_main_logs_startup(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep caplog's handler in place instead of letting basicConfig(force=True) remove it.
    monkeypatch.setattr("pocketdesk.__main__.setup_logging", lambda level: None)
    monkeypatch.setattr("pocketdesk.__main__.run", _noop)
    with caplog.at_level(logging.INFO, logger="pocketdesk"):
        main()
    assert "starting on port 8765" in caplog.text
