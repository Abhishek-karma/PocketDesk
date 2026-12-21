"""Cursor compositing and cropping helpers."""

from __future__ import annotations

from pocketdesk.screen.cursor_types import CursorImage, CursorSnapshot

FALLBACK_RADIUS = 7


def _premultiplied_pixel(
    buffer: bytearray,
    index: int,
    blue: int,
    green: int,
    red: int,
    alpha: int,
) -> None:
    inverse = 255 - alpha
    buffer[index] = min(255, blue + (buffer[index] * inverse + 127) // 255)
    buffer[index + 1] = min(255, green + (buffer[index + 1] * inverse + 127) // 255)
    buffer[index + 2] = min(255, red + (buffer[index + 2] * inverse + 127) // 255)
    buffer[index + 3] = 255


def composite_image(
    buffer: bytearray,
    width: int,
    height: int,
    image: CursorImage,
    left: int,
    top: int,
) -> bool:
    """Composite a premultiplied BGRA cursor image at buffer ``(left, top)``."""
    source = image.bgra
    drew = False
    x_start = max(0, left)
    x_end = min(width, left + image.width)
    y_start = max(0, top)
    y_end = min(height, top + image.height)
    for y in range(y_start, y_end):
        source_row = (y - top) * image.width * 4
        target_row = y * width * 4
        for x in range(x_start, x_end):
            source_index = source_row + (x - left) * 4
            alpha = source[source_index + 3]
            if alpha == 0:
                continue
            _premultiplied_pixel(
                buffer,
                target_row + x * 4,
                source[source_index],
                source[source_index + 1],
                source[source_index + 2],
                alpha,
            )
            drew = True
    return drew


def composite_ring(buffer: bytearray, width: int, height: int, x: int, y: int) -> bool:
    """Draw a high-contrast fallback ring centred on ``(x, y)``."""
    drew = False
    reach = FALLBACK_RADIUS + 1
    for offset_y in range(-reach, reach + 1):
        for offset_x in range(-reach, reach + 1):
            target_x = x + offset_x
            target_y = y + offset_y
            if not (0 <= target_x < width and 0 <= target_y < height):
                continue
            distance = offset_x * offset_x + offset_y * offset_y
            if 25 <= distance <= 49:
                color = (255, 255, 255)
            elif 16 <= distance < 25 or 49 < distance <= 64:
                color = (16, 16, 20)
            else:
                continue
            index = (target_y * width + target_x) * 4
            buffer[index : index + 4] = bytes((*color, 255))
            drew = True
    return drew


def composite_cursor(
    buffer: bytearray,
    width: int,
    height: int,
    cursor: CursorSnapshot,
    *,
    origin_x: int = 0,
    origin_y: int = 0,
) -> bool:
    """Composite ``cursor`` into a monitor capture whose origin is given."""
    if cursor.image is None:
        return composite_ring(
            buffer, width, height, cursor.x - origin_x, cursor.y - origin_y
        )
    left = cursor.x - cursor.image.hotspot_x - origin_x
    top = cursor.y - cursor.image.hotspot_y - origin_y
    return composite_image(buffer, width, height, cursor.image, left, top)


def _crop_cursor(
    pixels: bytes, size: int, margin: int, hotspot_x: int, hotspot_y: int
) -> CursorImage | None:
    min_x = size
    min_y = size
    max_x = -1
    max_y = -1
    for y in range(size):
        row = y * size * 4
        for x in range(size):
            if pixels[row + x * 4 + 3]:
                min_x = min(min_x, x)
                max_x = max(max_x, x)
                min_y = min(min_y, y)
                max_y = max(max_y, y)
    if max_x < 0:
        return None
    width = max_x - min_x + 1
    height = max_y - min_y + 1
    rows = []
    for y in range(min_y, max_y + 1):
        start = (y * size + min_x) * 4
        rows.append(pixels[start : start + width * 4])
    return CursorImage(
        width=width,
        height=height,
        hotspot_x=margin + hotspot_x - min_x,
        hotspot_y=margin + hotspot_y - min_y,
        bgra=b"".join(rows),
    )
