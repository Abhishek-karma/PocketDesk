"""QR rendering for the console and for the tray window image."""

from __future__ import annotations

import os
from pathlib import Path

import qrcode

from pocketdesk.fs_security import restrict_file


def qr_ascii(text: str) -> str:
    """Render a QR code as terminal-friendly block characters."""
    code = qrcode.QRCode(border=1)
    code.add_data(text)
    code.make(fit=True)
    return "\n".join(
        "".join("██" if cell else "  " for cell in row) for row in code.get_matrix()
    )


def qr_png(text: str, path: Path) -> Path:
    """Write a QR image to ``path`` and return it."""
    code = qrcode.QRCode(border=2)
    code.add_data(text)
    code.make(fit=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    code.make_image(fill_color="black", back_color="white").save(path)
    if os.name == "posix":
        path.chmod(0o600)
    else:
        restrict_file(path)
    return path
