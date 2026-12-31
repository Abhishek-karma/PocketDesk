"""Opt-in, user-initiated updater against GitHub Releases (SHA-256 verified).

Only runs when explicitly triggered by the user in Settings.  Never phones home
in the background.  Enforces HTTPS, strict host/redirect allowlists, response
size caps, and mandatory SHA-256 verification against ``SHA256SUMS*.txt``
before exposing or launching any downloaded executable.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pocketdesk import __version__
from pocketdesk.fs_security import restrict_file

LOGGER = logging.getLogger("pocketdesk.updater")

GITHUB_REPO = "Abhishek-karma/PocketDesk"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
ALLOWED_HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
MAX_API_BYTES = 1 * 1024 * 1024
MAX_CHECKSUM_BYTES = 256 * 1024
MAX_ASSET_BYTES = 250 * 1024 * 1024
MAX_REDIRECTS = 5
REQUEST_TIMEOUT_S = 15.0
_CHUNK_BYTES = 64 * 1024

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SHA_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?([^\s/\\]+)$")


class UpdateError(RuntimeError):
    """Raised when an update check, download or verification fails safely."""


@dataclass(frozen=True)
class UpdateCheckResult:
    status: str  # "up_to_date" | "update_available" | "error"
    current_version: str
    latest_version: str = ""
    release_url: str = RELEASES_PAGE_URL
    notes: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    checksum_url: str = ""
    message: str = ""

    @property
    def has_update(self) -> bool:
        return self.status == "update_available"

    @property
    def is_installer(self) -> bool:
        lower = self.asset_name.lower()
        return lower.endswith(("-setup.exe", "setup.exe"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "release_url": self.release_url,
            "notes": self.notes,
            "asset_name": self.asset_name,
            "asset_size": self.asset_size,
            "has_checksum": bool(self.checksum_url),
            "is_installer": self.is_installer,
            "message": self.message,
        }


def parse_version(value: str) -> tuple[int, int, int] | None:
    """Parse a strict ``MAJOR.MINOR.PATCH`` version (optional leading ``v``)."""
    match = _SEMVER_RE.match(value.strip())
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def is_newer_version(current: str, candidate: str) -> bool:
    cur = parse_version(current)
    cand = parse_version(candidate)
    if cur is None or cand is None:
        return False
    return cand > cur


def validate_https_url(
    url: str, *, allowed_hosts: frozenset[str] = ALLOWED_HOSTS
) -> str:
    """Require HTTPS and a hostname in ``allowed_hosts``."""
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in allowed_hosts:
        raise UpdateError(f"Blocked untrusted update URL host: {host or 'invalid'}")
    if parsed.username or parsed.password:
        raise UpdateError("Blocked update URL containing credentials")
    return url


def _safe_asset_name(name: str) -> str:
    cleaned = name.strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in cleaned)
    ):
        raise UpdateError("Update asset filename is invalid.")
    return cleaned


class _AllowlistedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        super().__init__()
        self._redirects = 0

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        self._redirects += 1
        if self._redirects > MAX_REDIRECTS:
            raise UpdateError("Too many redirects while contacting GitHub Releases.")
        validate_https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_AllowlistedRedirectHandler())


def _open_url(
    url: str, *, timeout: float = REQUEST_TIMEOUT_S, accept: str = "*/*"
) -> Any:
    validate_https_url(url)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"PocketDesk/{__version__}",
            "Accept": accept,
        },
        method="GET",
    )
    opener = _build_opener()
    return opener.open(request, timeout=timeout)


def _read_capped(response: Any, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise UpdateError("Update response exceeded the allowed size limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse standard ``sha256sum`` output into ``{filename: lowercase_hex}``."""
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _SHA_LINE_RE.match(line)
        if match is None:
            continue
        digest, name = match.group(1).lower(), match.group(2)
        result[name] = digest
    return result


def _select_windows_assets(
    assets: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str]:
    setup_asset: dict[str, Any] | None = None
    portable_asset: dict[str, Any] | None = None
    checksum_url = ""
    fallback_checksum_url = ""
    for item in assets:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        if not name or not url:
            continue
        lower = name.lower()
        if lower == "sha256sums.txt":
            checksum_url = url
        elif lower == "sha256sums-windows.txt":
            fallback_checksum_url = url
        elif lower.startswith("pocketdesk-") and lower.endswith("-setup.exe"):
            setup_asset = item
        elif lower == "pocketdesk.exe":
            portable_asset = item
    chosen = setup_asset or portable_asset
    return chosen, checksum_url or fallback_checksum_url


def check_for_update(
    current_version: str = __version__,
    *,
    timeout: float = REQUEST_TIMEOUT_S,
) -> UpdateCheckResult:
    """Check GitHub Releases for a newer stable PocketDesk version."""
    try:
        with _open_url(
            LATEST_RELEASE_API,
            timeout=timeout,
            accept="application/vnd.github+json",
        ) as response:
            raw = _read_capped(response, MAX_API_BYTES)
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise UpdateError("Unexpected release response from GitHub.")
        if payload.get("draft") or payload.get("prerelease"):
            return UpdateCheckResult(
                status="up_to_date",
                current_version=current_version,
                message=f"You are on PocketDesk {current_version}. No newer stable release found.",
            )
        tag = str(payload.get("tag_name") or "").strip()
        latest = tag.lstrip("v")
        if parse_version(latest) is None:
            raise UpdateError("Latest release tag is not a valid version number.")
        release_url = str(payload.get("html_url") or RELEASES_PAGE_URL)
        try:
            validate_https_url(release_url, allowed_hosts=frozenset({"github.com"}))
        except UpdateError:
            release_url = RELEASES_PAGE_URL
        raw_notes = str(payload.get("body") or "").strip()
        notes = raw_notes[:800] + ("…" if len(raw_notes) > 800 else "")
        if not is_newer_version(current_version, latest):
            return UpdateCheckResult(
                status="up_to_date",
                current_version=current_version,
                latest_version=latest,
                release_url=release_url,
                message=f"You are up to date (PocketDesk {current_version}).",
            )
        raw_assets = payload.get("assets")
        assets = raw_assets if isinstance(raw_assets, list) else []
        chosen, checksum_url = _select_windows_assets(assets)
        asset_name = ""
        asset_url = ""
        asset_size = 0
        if chosen is not None:
            asset_name = _safe_asset_name(str(chosen.get("name") or ""))
            asset_url = validate_https_url(
                str(chosen.get("browser_download_url") or "")
            )
            raw_size = chosen.get("size")
            if isinstance(raw_size, int) and raw_size >= 0:
                asset_size = raw_size
        if checksum_url:
            checksum_url = validate_https_url(checksum_url)
        return UpdateCheckResult(
            status="update_available",
            current_version=current_version,
            latest_version=latest,
            release_url=release_url,
            notes=notes,
            asset_name=asset_name,
            asset_url=asset_url,
            asset_size=asset_size,
            checksum_url=checksum_url,
            message=(
                f"PocketDesk {latest} is available. "
                "Verify the release is expected before installing (EXE is not yet Authenticode-signed)."
            ),
        )
    except UpdateError as exc:
        return UpdateCheckResult(
            status="error", current_version=current_version, message=str(exc)
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        LOGGER.debug("update check network error", exc_info=True)
        return UpdateCheckResult(
            status="error",
            current_version=current_version,
            message="Could not reach GitHub Releases. Check your internet connection and try again.",
        )
    except (ValueError, UnicodeDecodeError):
        LOGGER.debug("update check parse error", exc_info=True)
        return UpdateCheckResult(
            status="error",
            current_version=current_version,
            message="Could not read release information from GitHub.",
        )


def download_and_verify_update(
    info: UpdateCheckResult,
    *,
    dest_dir: Path | None = None,
    timeout: float = REQUEST_TIMEOUT_S,
) -> Path:
    """Download the checked release asset and verify its exact SHA-256."""
    if not info.has_update:
        raise UpdateError("No newer update is ready to download.")
    if not info.asset_url or not info.asset_name:
        raise UpdateError("The latest release does not include a Windows executable.")
    if not info.checksum_url:
        raise UpdateError(
            "The latest release is missing SHA256SUMS.txt; refusing download."
        )
    if info.asset_size > MAX_ASSET_BYTES:
        raise UpdateError("Update file is larger than the allowed limit.")

    asset_name = _safe_asset_name(info.asset_name)
    validate_https_url(info.asset_url)
    validate_https_url(info.checksum_url)

    with _open_url(info.checksum_url, timeout=timeout) as sum_resp:
        sum_bytes = _read_capped(sum_resp, MAX_CHECKSUM_BYTES)
    checksums = parse_sha256sums(sum_bytes.decode("utf-8", errors="strict"))
    expected = checksums.get(asset_name)
    if not expected:
        raise UpdateError(f"Checksum for {asset_name} was not found in SHA256SUMS.txt.")

    target_dir = dest_dir or (Path(tempfile.gettempdir()) / "PocketDesk" / "updates")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / asset_name
    tmp = target_dir / f".{asset_name}.part"
    hasher = hashlib.sha256()
    total = 0
    try:
        with (
            _open_url(info.asset_url, timeout=max(timeout, 60.0)) as response,
            tmp.open("wb") as handle,
        ):
            while True:
                chunk = response.read(_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ASSET_BYTES:
                    raise UpdateError(
                        "Update download exceeded the allowed size limit."
                    )
                hasher.update(chunk)
                handle.write(chunk)
        actual = hasher.hexdigest().lower()
        if not hmac.compare_digest(actual, expected):
            raise UpdateError(
                "SHA-256 verification failed. The downloaded file was deleted for safety."
            )
        restrict_file(tmp)
        os.replace(tmp, target)
        LOGGER.info("verified update download name=%s bytes=%d", asset_name, total)
        return target
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def launch_verified_update(path: Path, *, is_installer: bool = True) -> str:
    """Launch a verified Setup installer or reveal a portable EXE on Windows."""
    if sys.platform != "win32":
        raise UpdateError("Installing updates is only supported on Windows.")
    resolved = path.resolve()
    if not resolved.is_file() or resolved.suffix.lower() != ".exe":
        raise UpdateError("Verified installer file is missing.")
    if is_installer:
        os.startfile(str(resolved))
        return "launched"
    subprocess.Popen(
        ["explorer.exe", f"/select,{resolved}"],
        close_fds=True,
    )
    return "opened_folder"
