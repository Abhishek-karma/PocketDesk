"""Shared drawing for the PocketDesk app icon.

One source of truth for the monitor + phone logo used by the Windows tray,
the Windows .ico and the Android launcher icons.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

CANVAS = 1024
BLUE = (59, 130, 246, 255)
DARK = (8, 15, 30, 255)
WHITE = (248, 250, 252, 255)


def draw_pocketdesk(size: int = 1024) -> Image.Image:
    """Draw the PocketDesk logo (phone in front of a monitor) on a blue tile."""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    s = size / CANVAS
    draw.rounded_rectangle(
        (24 * s, 24 * s, (CANVAS - 24) * s, (CANVAS - 24) * s),
        radius=210 * s,
        fill=BLUE,
    )
    draw.rounded_rectangle(
        (150 * s, 220 * s, 760 * s, 620 * s),
        radius=48 * s,
        outline=WHITE,
        width=max(1, int(36 * s)),
    )
    draw.rounded_rectangle(
        (190 * s, 260 * s, 720 * s, 580 * s), radius=26 * s, fill=DARK
    )
    draw.polygon(
        [
            (355 * s, 350 * s),
            (470 * s, 465 * s),
            (418 * s, 476 * s),
            (452 * s, 548 * s),
            (408 * s, 566 * s),
            (378 * s, 492 * s),
            (340 * s, 530 * s),
        ],
        fill=WHITE,
    )
    draw.rounded_rectangle(
        (415 * s, 620 * s, 495 * s, 700 * s), radius=18 * s, fill=WHITE
    )
    draw.rounded_rectangle(
        (315 * s, 700 * s, 595 * s, 752 * s), radius=26 * s, fill=WHITE
    )
    draw.rounded_rectangle(
        (640 * s, 450 * s, 900 * s, 920 * s),
        radius=72 * s,
        fill=DARK,
        outline=WHITE,
        width=max(1, int(30 * s)),
    )
    draw.rounded_rectangle(
        (680 * s, 520 * s, 860 * s, 760 * s), radius=22 * s, fill=BLUE
    )
    draw.ellipse((748 * s, 820 * s, 792 * s, 864 * s), fill=WHITE)
    return image
