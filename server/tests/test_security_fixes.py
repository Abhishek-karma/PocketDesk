"""Regression tests for the senior-architect gap fixes (SEC/PROTO/M8)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from pocketdesk import fs_security
from pocketdesk.app import PocketDeskServer
from pocketdesk.auth.tls import load_or_create
from pocketdesk.auth.tokens import TokenStore
from pocketdesk.clock import FakeClock
from pocketdesk.config import Settings
from pocketdesk.files.transfer import sanitize_filename
from pocketdesk.input.base import Injectors
from pocketdesk.screen.capture import CapturedFrame, MssScreen, RawCapture


def test_bind_address_must_stay_on_lan() -> None:
    assert Settings(bind_address="127.0.0.1").bind_address == "127.0.0.1"
    assert Settings(bind_address="192.168.1.10").bind_address == "192.168.1.10"
    assert Settings(bind_address="::").bind_address == "::"
    for bad in ("8.8.8.8", "1.1.1.1", "example.com", "not-an-ip"):
        with pytest.raises(ValueError, match="bind_address"):
            Settings(bind_address=bad)
    with pytest.raises(ValueError, match="max_concurrent_transfers"):
        Settings(max_concurrent_transfers=0)


def test_reserved_names_with_multiple_extensions() -> None:
    for name in ("CON.txt", "CON.tar.gz", "prn.photo.jpg", "COM1.log", "NUL"):
        with pytest.raises(ValueError, match="reserved"):
            sanitize_filename(name)
    assert sanitize_filename("console.txt") == "console.txt"
    assert sanitize_filename("._note_.") == "_note_"


def test_restrict_file_posix_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Path, int]] = []

    def fake_chmod(self: Path, mode: int) -> None:
        calls.append((self, mode))

    monkeypatch.setattr(Path, "chmod", fake_chmod)
    monkeypatch.setattr(fs_security.os, "name", "posix")
    path = tmp_path / "secret.txt"
    fs_security.restrict_file(path)
    assert calls == [(path, 0o600)]


def test_restrict_file_windows_uses_icacls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> object:
        calls.append(args)
        return SimpleNamespace(returncode=0)

    path = tmp_path / "secret.txt"
    path.write_text("x", encoding="utf-8")
    monkeypatch.setattr(fs_security.os, "name", "nt")
    monkeypatch.setattr(fs_security.subprocess, "run", fake_run)
    monkeypatch.setenv("USERNAME", "Alice")
    monkeypatch.setenv("USERDOMAIN", "PC")
    fs_security.restrict_file(path)
    assert calls
    exe = calls[0][0].lower()
    assert exe == "icacls" or exe.endswith("\\system32\\icacls.exe")
    assert "/inheritance:r" in calls[0]
    assert "/grant:r" in calls[0]
    grant = calls[0][-1]
    assert grant == "PC\\Alice:(F)" or (
        grant.startswith("*S-1-") and grant.endswith(":(F)")
    )


def test_authenticate_reports_first_use_once(tmp_path: Path) -> None:
    clock = FakeClock()
    store = TokenStore(tmp_path / "tokens.json", clock)
    token = store.issue("Pixel 8")
    record, first_use = store.authenticate(token)
    assert record is not None and first_use is True
    record, first_use = store.authenticate(token)
    assert record is not None and first_use is False
    assert store.authenticate("wrong") == (None, False)
    reloaded = TokenStore(tmp_path / "tokens.json", clock)
    _, first_use = reloaded.authenticate(token)
    assert first_use is False


def make_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PocketDeskServer:
    monkeypatch.setattr("pocketdesk.app.private_addresses", lambda: ("192.168.1.10",))
    settings = Settings(config_dir=tmp_path, port=8765, server_name="TEST-PC")
    return PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
    )


def test_show_qr_does_not_persist_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    server = make_server(tmp_path, monkeypatch)
    server.tls = load_or_create(tmp_path, ("192.168.1.10",), "TEST-PC")
    server.show_qr()
    out = capsys.readouterr().out
    assert "https://192.168.1.10:8765/?code=" in out
    assert list(tmp_path.glob("*qr*")) == []
    assert not (tmp_path / "pairing-qr.png").exists()


def test_show_qr_falls_back_to_ascii_on_cp1252_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    server = make_server(tmp_path, monkeypatch)
    server.tls = load_or_create(tmp_path, ("192.168.1.10",), "TEST-PC")
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr("pocketdesk.app.sys.stdout", stream)
    server.show_qr()
    stream.flush()
    output = stream.buffer.getvalue().decode("cp1252")  # type: ignore[attr-defined]
    assert "https://192.168.1.10:8765/?code=" in output
    assert "##" in output
    assert "██" not in output


def test_show_qr_skips_when_stdout_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = make_server(tmp_path, monkeypatch)
    server.tls = load_or_create(tmp_path, ("192.168.1.10",), "TEST-PC")
    monkeypatch.setattr("pocketdesk.app.sys.stdout", None)
    server.show_qr()  # must not raise in a windowed build


def test_display_qr_uses_cleanable_temp_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = make_server(tmp_path, monkeypatch)
    server.tls = load_or_create(tmp_path, ("192.168.1.10",), "TEST-PC")
    opened: list[Path] = []

    def fake_startfile(path: object) -> None:
        opened.append(Path(str(path)))

    monkeypatch.setattr("pocketdesk.app.sys.platform", "win32")
    monkeypatch.setattr("pocketdesk.app.os.startfile", fake_startfile, raising=False)
    server.display_qr()
    try:
        assert len(opened) == 1
        image = opened[0]
        assert image.exists()
        assert tmp_path not in image.parents
        assert list(tmp_path.glob("*qr*")) == []
    finally:
        server._clear_qr_image()
    assert not opened[0].exists()


async def test_refused_start_leaves_no_tls_material(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("pocketdesk.app.private_addresses", lambda: ())
    monkeypatch.setattr(PocketDeskServer, "show_qr", lambda self: None)
    settings = Settings(config_dir=tmp_path, port=0, server_name="TEST-PC")
    server = PocketDeskServer(
        settings,
        injectors=Injectors(),
        screen_source=None,
    )
    with pytest.raises(RuntimeError, match="no private LAN interface"):
        await server.start()
    assert not (tmp_path / "cert.pem").exists()
    assert not (tmp_path / "key.pem").exists()


def test_mss_encode_uses_independent_buffers() -> None:
    class FakeCursor:
        def snapshot(self) -> None:
            return None

    source = MssScreen(cursor_provider=FakeCursor())  # type: ignore[arg-type]
    assert not hasattr(source, "_encode_buffer")

    def raw(value: int) -> RawCapture:
        size = 16
        return RawCapture(
            bgra=bytes([value, value, value, 255]) * (size * size),
            width=size,
            height=size,
            left=0,
            top=0,
            monitor_width=size,
            monitor_height=size,
            desktop_width=size,
            desktop_height=size,
            monitors=1,
        )

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        red = pool.submit(source.encode, raw(255), 1.0, 90).result()
        blue = pool.submit(source.encode, raw(0), 1.0, 90).result()
    assert isinstance(red, CapturedFrame) and isinstance(blue, CapturedFrame)
    assert red.jpeg != blue.jpeg
    assert len(red.jpeg) > 0 and len(blue.jpeg) > 0
