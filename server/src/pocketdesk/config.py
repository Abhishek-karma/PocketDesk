"""Settings, user paths and logging setup for the PocketDesk server."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import platform
import socket
import sys
import tomllib
from dataclasses import dataclass, field, fields, replace
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, get_type_hints

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
ENV_PREFIX = "POCKETDESK_"
VALID_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

LOGGER = logging.getLogger("pocketdesk")


def default_config_dir() -> Path:
    """Return the per-user config directory for the current OS."""
    system = platform.system()
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        root = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    elif system == "Darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        root = Path(xdg) if xdg else Path.home() / ".config"
    return root / "PocketDesk"


@dataclass(frozen=True)
class Settings:
    """Server settings. See docs/ARCHITECTURE.md for the full table."""

    config_dir: Path = field(default_factory=default_config_dir)
    bind_address: str = "0.0.0.0"
    port: int = 8765
    server_name: str = field(default_factory=socket.gethostname)
    pairing_code_ttl_s: int = 120
    max_pair_attempts: int = 5
    ip_lockout_minutes: int = 5
    pairing_global_rate_per_min: int = 20
    # Unattended session limits. They cannot be disabled (ADR-0005).
    unattended_idle_timeout_s: int = 900
    unattended_session_max_s: int = 7 * 24 * 3600
    max_file_size_bytes: int = 2 * 1024**3
    per_device_quota_bytes: int = 10 * 1024**3
    total_quota_bytes: int = 100 * 1024**3
    free_disk_floor_bytes: int = 5 * 1024**3
    file_credit_window_bytes: int = 256 * 1024
    # R10 allows a 500 MB upload plus protocol overhead. The relay still has
    # independent frame, byte-rate, idle and configured session limits.
    relay_session_max_bytes: int = 600_000_000
    allow_executables: bool = False
    allow_system_actions: bool = False
    single_controller: bool = False
    max_concurrent_transfers: int = 2
    # An upload with no accepted chunk or credit request for this long is
    # discarded and its quota reservation is released. Cannot be disabled.
    file_transfer_idle_timeout_s: int = 300
    panic_hotkey: str = "ctrl+alt+shift+p"
    screen_capture_cursor: bool = True
    log_level: str = "INFO"
    transport_profile: str = "lan"
    relay_url: str = ""

    def __post_init__(self) -> None:
        if not 0 <= self.port <= 65535:  # 0 = ephemeral port for tests
            raise ValueError("port must be between 0 and 65535")
        if self.max_file_size_bytes < 0:
            raise ValueError("max_file_size_bytes must be non-negative")
        if self.per_device_quota_bytes < 0:
            raise ValueError("per_device_quota_bytes must be non-negative")
        if self.total_quota_bytes < 0:
            raise ValueError("total_quota_bytes must be non-negative")
        if self.free_disk_floor_bytes < 0:
            raise ValueError("free_disk_floor_bytes must be non-negative")
        if self.file_credit_window_bytes < 1:
            raise ValueError("file_credit_window_bytes must be at least 1")
        if self.relay_session_max_bytes < 1:
            raise ValueError("relay_session_max_bytes must be at least 1")
        if self.max_concurrent_transfers < 1:
            raise ValueError("max_concurrent_transfers must be at least 1")
        if self.file_transfer_idle_timeout_s < 1:
            raise ValueError("file_transfer_idle_timeout_s must be at least 1")
        if self.log_level.upper() not in VALID_LEVELS:
            raise ValueError(f"invalid log_level: {self.log_level!r}")
        if not self.server_name.strip():
            raise ValueError("server_name must not be empty")
        if self.pairing_code_ttl_s < 1:
            raise ValueError("pairing_code_ttl_s must be at least 1")
        if self.max_pair_attempts < 1:
            raise ValueError("max_pair_attempts must be at least 1")
        if self.ip_lockout_minutes < 0:
            raise ValueError("ip_lockout_minutes must be non-negative")
        if self.pairing_global_rate_per_min < 1:
            raise ValueError("pairing_global_rate_per_min must be at least 1")
        if self.unattended_idle_timeout_s < 1:
            raise ValueError("unattended_idle_timeout_s must be at least 1")
        if self.unattended_session_max_s < 1:
            raise ValueError("unattended_session_max_s must be at least 1")
        if self.transport_profile not in {"lan", "internet"}:
            raise ValueError("transport_profile must be lan or internet")
        try:
            bind = ipaddress.ip_address(self.bind_address)
        except ValueError as exc:
            raise ValueError(f"invalid bind_address: {self.bind_address!r}") from exc
        if not (
            bind.is_unspecified
            or bind.is_loopback
            or bind.is_private
            or bind.is_link_local
        ):
            raise ValueError("bind_address must be private, loopback or unspecified")

    @property
    def config_path(self) -> Path:
        """Path of the TOML settings file inside ``config_dir``."""
        return self.config_dir / "config.toml"


def _coerce(value: object, target: type[Any]) -> Any:
    """Coerce a TOML/env value to the declared setting type."""
    if target is Path:
        return Path(str(value))
    if target is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in {"true", "1", "yes", "on"}:
            return True
        if isinstance(value, str) and value.lower() in {"false", "0", "no", "off"}:
            return False
        raise ValueError(f"invalid boolean: {value!r}")
    if target is int:
        return int(str(value))
    if target is str:
        return str(value)
    raise ValueError(f"unsupported setting type: {target!r}")


def load_settings(path: Path | None = None) -> Settings:
    """Load defaults, then a TOML file, then ``POCKETDESK_*`` env overrides."""
    base = Settings()
    target = path or base.config_path
    raw: dict[str, object] = {}
    if target.is_file():
        loaded = tomllib.loads(target.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("config file must contain a TOML table")
        raw.update(loaded)

    hints = get_type_hints(Settings)
    known = {item.name for item in fields(Settings)}
    for name in known:
        env_value = os.environ.get(f"{ENV_PREFIX}{name.upper()}")
        if env_value is not None:
            raw[name] = env_value

    overrides = {
        name: _coerce(value, hints[name])
        for name, value in raw.items()
        if name in known
    }
    return replace(base, **overrides)


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    """Write settings as TOML and return the path written."""
    target = path or settings.config_path
    target.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for item in fields(settings):
        value = getattr(settings, item.name)
        if isinstance(value, Path):
            rendered = json.dumps(str(value))
        elif isinstance(value, bool):
            rendered = "true" if value else "false"
        elif isinstance(value, (int, float)):
            rendered = str(value)
        else:
            rendered = json.dumps(value)
        lines.append(f"{item.name} = {rendered}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def setup_logging(level: str = "INFO", log_file: Path | None = None) -> None:
    """Configure the root logger. Never log tokens or typed text.

    Frozen builds pass a rotating file path because they have no console.
    """
    handlers: list[logging.Handler] = []
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                log_file,
                maxBytes=1_000_000,
                backupCount=3,
                encoding="utf-8",
            )
        )
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=level.upper(),
        format=LOG_FORMAT,
        handlers=handlers,
        force=True,
    )
