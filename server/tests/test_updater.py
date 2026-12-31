"""Tests for the opt-in GitHub Releases updater and SHA-256 verification."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any, Self

import pytest

from pocketdesk.updater import (
    UpdateCheckResult,
    UpdateError,
    check_for_update,
    download_and_verify_update,
    is_newer_version,
    parse_sha256sums,
    parse_version,
    validate_https_url,
)


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def test_version_parsing_and_comparison() -> None:
    assert parse_version("0.1.3") == (0, 1, 3)
    assert parse_version("v1.2.10") == (1, 2, 10)
    assert parse_version("0.1.3-beta.1") is None
    assert parse_version("latest") is None
    assert is_newer_version("0.1.3", "0.1.4") is True
    assert is_newer_version("0.1.3", "v0.2.0") is True
    assert is_newer_version("0.1.3", "0.1.3") is False
    assert is_newer_version("0.1.3", "0.1.2") is False
    assert is_newer_version("0.1.3", "0.1.4-rc1") is False


def test_url_allowlist_and_sha256_parsing() -> None:
    assert validate_https_url(
        "https://api.github.com/repos/Abhishek-karma/PocketDesk/releases/latest"
    ).startswith("https://api.github.com/")
    assert validate_https_url(
        "https://objects.githubusercontent.com/abc/setup.exe"
    ).startswith("https://objects.githubusercontent.com/")
    assert validate_https_url(
        "https://release-assets.githubusercontent.com/github-production-release-asset/1/2"
    ).startswith("https://release-assets.githubusercontent.com/")
    for bad in (
        "http://github.com/Abhishek-karma/PocketDesk/releases",
        "https://evil.example.com/setup.exe",
        "https://evil.githubusercontent.com/setup.exe",
        "https://user:pass@github.com/Abhishek-karma/PocketDesk/releases",
        "file:///C:/Windows/System32/cmd.exe",
    ):
        with pytest.raises(UpdateError):
            validate_https_url(bad)

    digest = "a" * 64
    parsed = parse_sha256sums(
        f"# comment\n{digest.upper()}  PocketDesk-0.1.4-Setup.exe\n"
        f"{'b' * 64} *PocketDesk.exe\n"
        f"{'c' * 64}  ../escape.exe\n"
    )
    assert parsed == {
        "PocketDesk-0.1.4-Setup.exe": digest,
        "PocketDesk.exe": "b" * 64,
    }


def test_check_for_update_selects_setup_and_checksum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "tag_name": "v0.1.4",
        "html_url": "https://github.com/Abhishek-karma/PocketDesk/releases/tag/v0.1.4",
        "body": "Bug fixes and updater.",
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": "PocketDesk.exe",
                "size": 100,
                "browser_download_url": "https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/PocketDesk.exe",
            },
            {
                "name": "PocketDesk-0.1.4-Setup.exe",
                "size": 200,
                "browser_download_url": "https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/PocketDesk-0.1.4-Setup.exe",
            },
            {
                "name": "SHA256SUMS.txt",
                "size": 90,
                "browser_download_url": "https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/SHA256SUMS.txt",
            },
        ],
    }

    def fake_open(url: str, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("pocketdesk.updater._open_url", fake_open)
    result = check_for_update("0.1.3")
    assert result.has_update is True
    assert result.latest_version == "0.1.4"
    assert result.asset_name == "PocketDesk-0.1.4-Setup.exe"
    assert result.is_installer is True
    assert result.checksum_url.endswith("SHA256SUMS.txt")

    up_to_date = check_for_update("0.1.4")
    assert up_to_date.status == "up_to_date"
    assert up_to_date.has_update is False


def test_check_for_update_blocks_untrusted_asset_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "tag_name": "v0.2.0",
        "html_url": "https://github.com/Abhishek-karma/PocketDesk/releases/tag/v0.2.0",
        "assets": [
            {
                "name": "PocketDesk-0.2.0-Setup.exe",
                "size": 200,
                "browser_download_url": "https://evil.example.com/PocketDesk-0.2.0-Setup.exe",
            }
        ],
    }
    monkeypatch.setattr(
        "pocketdesk.updater._open_url",
        lambda url, **kw: _FakeResponse(json.dumps(payload).encode("utf-8")),
    )
    result = check_for_update("0.1.3")
    assert result.status == "error"
    assert "untrusted" in result.message.lower()


def test_download_and_verify_update_matches_and_rejects_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"verified-installer-bytes"
    good_hash = hashlib.sha256(data).hexdigest()
    info = UpdateCheckResult(
        status="update_available",
        current_version="0.1.3",
        latest_version="0.1.4",
        asset_name="PocketDesk-0.1.4-Setup.exe",
        asset_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/PocketDesk-0.1.4-Setup.exe",
        asset_size=len(data),
        checksum_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/SHA256SUMS.txt",
    )

    def fake_open_ok(url: str, **kwargs: Any) -> _FakeResponse:
        if url.endswith("SHA256SUMS.txt"):
            return _FakeResponse(f"{good_hash}  PocketDesk-0.1.4-Setup.exe\n".encode())
        return _FakeResponse(data)

    monkeypatch.setattr("pocketdesk.updater._open_url", fake_open_ok)
    saved = download_and_verify_update(info, dest_dir=tmp_path)
    assert saved == tmp_path / "PocketDesk-0.1.4-Setup.exe"
    assert saved.read_bytes() == data
    assert not (tmp_path / ".PocketDesk-0.1.4-Setup.exe.part").exists()

    def fake_open_bad(url: str, **kwargs: Any) -> _FakeResponse:
        if url.endswith("SHA256SUMS.txt"):
            return _FakeResponse(f"{'0' * 64}  PocketDesk-0.1.4-Setup.exe\n".encode())
        return _FakeResponse(data)

    monkeypatch.setattr("pocketdesk.updater._open_url", fake_open_bad)
    out_dir = tmp_path / "bad"
    with pytest.raises(UpdateError, match="SHA-256"):
        download_and_verify_update(info, dest_dir=out_dir)
    assert not (out_dir / "PocketDesk-0.1.4-Setup.exe").exists()
    assert not (out_dir / ".PocketDesk-0.1.4-Setup.exe.part").exists()


def test_download_refuses_missing_checksum(tmp_path: Path) -> None:
    info = UpdateCheckResult(
        status="update_available",
        current_version="0.1.3",
        latest_version="0.1.4",
        asset_name="PocketDesk-0.1.4-Setup.exe",
        asset_url="https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.4/PocketDesk-0.1.4-Setup.exe",
        checksum_url="",
    )
    with pytest.raises(UpdateError, match="SHA256SUMS"):
        download_and_verify_update(info, dest_dir=tmp_path)


def test_redirect_handler_allows_release_assets_and_blocks_other_hosts() -> None:
    import urllib.request

    from pocketdesk.updater import _AllowlistedRedirectHandler

    handler = _AllowlistedRedirectHandler()
    req = urllib.request.Request(
        "https://github.com/Abhishek-karma/PocketDesk/releases/download/v0.1.5/SHA256SUMS.txt"
    )
    redirected = handler.redirect_request(
        req,
        None,
        302,
        "Found",
        {},
        "https://release-assets.githubusercontent.com/github-production-release-asset/1/2",
    )
    assert redirected is not None
    assert redirected.full_url.startswith(
        "https://release-assets.githubusercontent.com/"
    )

    with pytest.raises(UpdateError, match="untrusted"):
        handler.redirect_request(
            req,
            None,
            302,
            "Found",
            {},
            "https://evil.githubusercontent.com/asset.exe",
        )
