"""Tests for per-user Windows startup (Run registry key) management."""

from __future__ import annotations

from pathlib import Path
from typing import Self

from pocketdesk.startup import (
    DEFAULT_STARTUP_NOTE,
    INSTALLER_MANAGED_NOTE,
    RUN_KEY_PATH,
    RUN_VALUE_NAME,
    UNSUPPORTED_NOTE,
    build_startup_command,
    get_startup_status,
    set_startup_enabled,
)


class _FakeKey:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class _FakeWinreg:
    HKEY_CURRENT_USER = 0x80000001
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self, initial: str | None = None) -> None:
        self.values: dict[tuple[str, str], str] = {}
        if initial is not None:
            self.values[(RUN_KEY_PATH, RUN_VALUE_NAME)] = initial

    def OpenKey(self, _root: int, path: str, _res: int, _acc: int) -> _FakeKey:
        if not any(k[0] == path for k in self.values):
            raise FileNotFoundError(path)
        return _FakeKey()

    def CreateKeyEx(self, _root: int, _path: str, _res: int, _acc: int) -> _FakeKey:
        return _FakeKey()

    def QueryValueEx(self, _key: _FakeKey, name: str) -> tuple[str, int]:
        key = (RUN_KEY_PATH, name)
        if key not in self.values:
            raise FileNotFoundError(name)
        return self.values[key], self.REG_SZ

    def SetValueEx(
        self, _key: _FakeKey, name: str, _res: int, _typ: int, value: str
    ) -> None:
        self.values[(RUN_KEY_PATH, name)] = value

    def DeleteValue(self, _key: _FakeKey, name: str) -> None:
        key = (RUN_KEY_PATH, name)
        if key not in self.values:
            raise FileNotFoundError(name)
        del self.values[key]


def test_build_startup_command_frozen_and_source(tmp_path: Path) -> None:
    exe = tmp_path / "Program Files" / "PocketDesk.exe"
    assert build_startup_command(frozen=True, executable=str(exe)) == f'"{exe}"'

    py = tmp_path / "python.exe"
    pyw = tmp_path / "pythonw.exe"
    py.write_text("", encoding="utf-8")
    assert build_startup_command(frozen=False, executable=str(py)) == (
        f'"{py}" -m pocketdesk'
    )
    pyw.write_text("", encoding="utf-8")
    assert build_startup_command(frozen=False, executable=str(py)) == (
        f'"{pyw}" -m pocketdesk'
    )


def test_startup_unsupported_off_windows() -> None:
    status = get_startup_status(platform="linux")
    assert status.supported is False
    assert status.enabled is False
    assert status.note == UNSUPPORTED_NOTE
    res = set_startup_enabled(True, platform="linux")
    assert res.supported is False and res.enabled is False


def test_startup_enable_and_disable_via_hkcu(tmp_path: Path) -> None:
    reg = _FakeWinreg()
    shortcut = tmp_path / "PocketDesk.lnk"  # does not exist

    initial = get_startup_status(
        platform="win32", winreg_mod=reg, shortcut_path=shortcut
    )
    assert initial.supported is True
    assert initial.enabled is False
    assert initial.note == DEFAULT_STARTUP_NOTE

    enabled = set_startup_enabled(
        True,
        platform="win32",
        winreg_mod=reg,
        shortcut_path=shortcut,
        command_factory=lambda: '"C:\\Program Files\\PocketDesk\\PocketDesk.exe"',
    )
    assert enabled.enabled is True
    assert (
        reg.values[(RUN_KEY_PATH, RUN_VALUE_NAME)]
        == '"C:\\Program Files\\PocketDesk\\PocketDesk.exe"'
    )

    disabled = set_startup_enabled(
        False, platform="win32", winreg_mod=reg, shortcut_path=shortcut
    )
    assert disabled.enabled is False
    assert (RUN_KEY_PATH, RUN_VALUE_NAME) not in reg.values


def test_startup_respects_common_startup_shortcut(tmp_path: Path, monkeypatch) -> None:
    reg = _FakeWinreg()
    shortcut = tmp_path / "PocketDesk.lnk"
    shortcut.write_text("lnk", encoding="utf-8")

    status = get_startup_status(
        platform="win32", winreg_mod=reg, shortcut_path=shortcut
    )
    assert status.enabled is True
    assert status.managed_by_installer is True
    assert status.note == INSTALLER_MANAGED_NOTE

    # Enabling does not write a duplicate HKCU Run entry when shortcut exists.
    set_startup_enabled(
        True,
        platform="win32",
        winreg_mod=reg,
        shortcut_path=shortcut,
        command_factory=lambda: '"PocketDesk.exe"',
    )
    assert (RUN_KEY_PATH, RUN_VALUE_NAME) not in reg.values

    # Unlink failure (non-admin) reports honest enabled=True state and note.
    orig_unlink = Path.unlink

    def deny_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == shortcut:
            raise PermissionError("admin required")
        orig_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", deny_unlink)
    still_on = set_startup_enabled(
        False, platform="win32", winreg_mod=reg, shortcut_path=shortcut
    )
    assert still_on.enabled is True
    assert still_on.managed_by_installer is True
    assert still_on.note == INSTALLER_MANAGED_NOTE
