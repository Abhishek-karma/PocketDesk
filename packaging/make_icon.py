"""Generate the project-owned PocketDesk icon (no third-party assets)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server" / "src"))

from PIL import Image

from pocketdesk.ui.icon import draw_pocketdesk

draw_icon = draw_pocketdesk


def main() -> None:
    target = Path(__file__).with_name("pocketdesk.ico")
    draw_icon(1024).save(
        target,
        format="ICO",
        sizes=[
            (16, 16),
            (24, 24),
            (32, 32),
            (48, 48),
            (64, 64),
            (128, 128),
            (256, 256),
        ],
    )
    print(f"wrote {target}")


if __name__ == "__main__":
    main()