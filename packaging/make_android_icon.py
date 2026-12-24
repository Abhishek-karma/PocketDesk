"""Generate Android launcher icons from the project-owned PocketDesk icon.

Reuses draw_icon() from make_icon.py so the Android icon matches the Windows
icon exactly. Writes legacy mipmap PNGs at every standard density.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server" / "src"))
from pocketdesk.ui.icon import draw_pocketdesk as draw_icon  # noqa: E402

RES = Path(__file__).resolve().parent.parent / "mobile" / "android" / "app" / "src" / "main" / "res"
SIZES = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}


def main() -> None:
    source = draw_icon()
    for folder, size in SIZES.items():
        out = RES / folder / "ic_launcher.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        source.resize((size, size), Image.LANCZOS).save(out, format="PNG")
        print(f"wrote {out} ({size}x{size})")


if __name__ == "__main__":
    main()