"""Generate the project-owned PocketDesk icon (no third-party assets)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

CANVAS = 1024
BLUE = (59, 130, 246, 255)
DARK = (8, 15, 30, 255)
WHITE = (248, 250, 252, 255)


def draw_icon() -> Image.Image:
    """Draw a phone in front of a monitor on a rounded blue tile."""
    image = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle((24, 24, CANVAS - 24, CANVAS - 24), radius=210, fill=BLUE)

    # Monitor body and screen.
    draw.rounded_rectangle((150, 220, 760, 620), radius=48, outline=WHITE, width=36)
    draw.rounded_rectangle((190, 260, 720, 580), radius=26, fill=DARK)
    draw.polygon(
        [
            (355, 350),
            (470, 465),
            (418, 476),
            (452, 548),
            (408, 566),
            (378, 492),
            (340, 530),
        ],
        fill=WHITE,
    )

    # Monitor stand and base.
    draw.rounded_rectangle((415, 620, 495, 700), radius=18, fill=WHITE)
    draw.rounded_rectangle((315, 700, 595, 752), radius=26, fill=WHITE)

    # Phone in front of the monitor.
    draw.rounded_rectangle(
        (640, 450, 900, 920), radius=72, fill=DARK, outline=WHITE, width=30
    )
    draw.rounded_rectangle((680, 520, 860, 760), radius=22, fill=BLUE)
    draw.ellipse((748, 820, 792, 864), fill=WHITE)
    return image


def main() -> None:
    target = Path(__file__).with_name("pocketdesk.ico")
    draw_icon().save(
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
