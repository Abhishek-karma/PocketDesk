"""Unit tests for settings, paths and config persistence."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from pocketdesk.config import (
    VALID_LEVELS,
    Settings,
    default_config_dir,
    load_settings,
    save_settings,
    setup_logging,
)


def test_defaults_match_architecture() -> None:
    settings = Settings()
    assert settings.bind_address == "0.0.0.0"
    assert settings.port == 8765
    assert settings.pairing_code_ttl_s == 120
    assert settings.max_pair_attempts == 5
    assert settings.ip_lockout_minutes == 5
    assert settings.pairing_global_rate_per_min == 20
    assert settings.max_file_size_bytes == 2 * 1024**3
    assert settings.allow_executables is False
    assert settings.allow_system_actions is False
    assert settings.max_concurrent_transfers == 2
    assert settings.per_device_quota_bytes == 10 * 1024**3
    assert settings.total_quota_bytes == 100 * 1024**3
    assert settings.free_disk_floor_bytes == 5 * 1024**3
    assert settings.file_credit_window_bytes == 256 * 1024
    assert settings.file_transfer_idle_timeout_s == 300
    assert settings.relay_session_max_bytes == 600_000_000
    assert settings.panic_hotkey == "ctrl+alt+shift+p"
    assert settings.log_level == "INFO"
    assert settings.screen_capture_cursor is True
    assert settings.config_path == settings.config_dir / "config.toml"


def test_default_config_dir_is_absolute() -> None:
    assert default_config_dir().is_absolute()
    assert default_config_dir().name == "PocketDesk"


def test_windows_config_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("pocketdesk.config.platform.system", lambda: "Windows")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    settings = Settings()
    assert settings.config_dir == tmp_path / "PocketDesk"


def test_load_toml_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("PORT", "ALLOW_SYSTEM_ACTIONS", "MAX_FILE_SIZE_BYTES"):
        monkeypatch.delenv(f"POCKETDESK_{name}", raising=False)
    path = tmp_path / "config.toml"
    path.write_text(
        "port = 9001\nallow_system_actions = true\nmax_file_size_bytes = 1024\n",
        encoding="utf-8",
    )
    settings = load_settings(path)
    assert settings.port == 9001
    assert settings.allow_system_actions is True
    assert settings.max_file_size_bytes == 1024


def test_screen_capture_cursor_toml_and_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("POCKETDESK_SCREEN_CAPTURE_CURSOR", raising=False)
    path = tmp_path / "config.toml"
    path.write_text("screen_capture_cursor = false\n", encoding="utf-8")
    assert load_settings(path).screen_capture_cursor is False

    monkeypatch.setenv("POCKETDESK_SCREEN_CAPTURE_CURSOR", "true")
    assert load_settings(path).screen_capture_cursor is True


def test_unknown_toml_keys_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('port = 8123\nunknown_key = "x"\n', encoding="utf-8")
    assert load_settings(path).port == 8123


def test_env_overrides_toml(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("port = 8000\n", encoding="utf-8")
    monkeypatch.setenv("POCKETDESK_PORT", "9002")
    monkeypatch.setenv("POCKETDESK_ALLOW_EXECUTABLES", "true")
    settings = load_settings(path)
    assert settings.port == 9002
    assert settings.allow_executables is True


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    original = Settings(config_dir=tmp_path, port=1234, allow_system_actions=True)
    path = save_settings(original)
    assert path == tmp_path / "config.toml"
    assert load_settings(path) == original


def test_invalid_values_are_rejected() -> None:
    with pytest.raises(ValueError, match="port"):
        Settings(port=65536)
    with pytest.raises(ValueError, match="log_level"):
        Settings(log_level="VERBOSE")
    with pytest.raises(ValueError, match="max_file_size_bytes"):
        Settings(max_file_size_bytes=-1)
    with pytest.raises(ValueError, match="file_transfer_idle_timeout_s"):
        Settings(file_transfer_idle_timeout_s=0)


def test_setup_logging_sets_level() -> None:
    setup_logging("DEBUG")
    assert logging.getLogger().level == logging.DEBUG
    assert VALID_LEVELS
    setup_logging("INFO")


def test_setup_logging_writes_rotating_file(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "pocketdesk.log"
    setup_logging("INFO", log_file)
    logging.getLogger("pocketdesk.test").info("packaging log check")
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert "packaging log check" in log_file.read_text(encoding="utf-8")
    setup_logging("INFO")
