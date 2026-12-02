"""Synthetic package artwork as PNG bytes (stdlib only).

These images are flat geometric compositions generated in code: they are NOT
photographs and depict no real product. The seed captions every one of them as
synthetic demo artwork.
"""

import struct
import zlib

Color = tuple[int, int, int]
Rect = tuple[int, int, int, int, Color]  # x0, y0, x1, y1 (exclusive), colour


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _render(width: int, height: int, background: Color, rects: list[Rect]) -> bytes:
    rows: list[bytes] = []
    bg = bytes(background)
    for y in range(height):
        row = bytearray(bg * width)
        for x0, y0, x1, y1, color in rects:
            if y0 <= y < y1:
                row[x0 * 3 : x1 * 3] = bytes(color) * (x1 - x0)
        rows.append(bytes(row))
    return _png(width, height, rows)


def package_artwork(seed: int, bag: Color, label: Color, ink: Color, width: int = 480, height: int = 600) -> bytes:
    """A stylised stand-up pouch: bag body, valve, paper label with ruled lines and a stripe."""
    margin = width // 8
    label_top = height * 2 // 5
    rects: list[Rect] = [
        (margin, height // 12, width - margin, height - height // 16, bag),            # pouch
        (margin, height // 12, width - margin, height // 12 + 14, ink),               # seal
        (width // 2 - 14, height // 5, width // 2 + 14, height // 5 + 28, ink),       # valve
        (margin + 28, label_top, width - margin - 28, height - height // 6, label),   # label
        (margin + 28, label_top, width - margin - 28, label_top + 22, ink),           # label band
    ]
    line_y = label_top + 60
    for i in range(4 + seed % 3):  # ruled "text" lines of varying length
        length = (width - 2 * margin - 100) * (5 + (seed + i * 3) % 5) // 10
        rects.append((margin + 50, line_y, margin + 50 + length, line_y + 8, ink))
        line_y += 30
    stripe_x = margin + 50 + (seed * 37) % 120
    rects.append((stripe_x, height - height // 6 - 40, stripe_x + 90, height - height // 6 - 26, ink))
    return _render(width, height, (232, 229, 222), rects)


def scene_artwork(seed: int, wall: Color, counter: Color, ink: Color, width: int = 640, height: int = 480) -> bytes:
    """A flat, abstract "café counter" scene for demo visits: wall, shelf, cups, counter.
    Not a photograph; depicts no real place."""
    counter_top = height * 3 // 5
    rects: list[Rect] = [
        (0, counter_top, width, height, counter),                                   # counter
        (0, counter_top, width, counter_top + 10, ink),                             # counter edge
        (width // 10, height // 6, width - width // 10, height // 6 + 8, ink),       # shelf
    ]
    for i in range(3 + seed % 3):                                                   # jars on the shelf
        x = width // 10 + 20 + i * ((width * 8 // 10 - 60) // (3 + seed % 3))
        h = 40 + (seed * 13 + i * 17) % 40
        rects.append((x, height // 6 - h, x + 36, height // 6, counter))
    for i in range(2 + seed % 2):                                                   # cups on the counter
        x = width // 4 + i * width // 5 + (seed * 11) % 30
        rects.append((x, counter_top - 46, x + 52, counter_top, (245, 243, 238)))
        rects.append((x + 52, counter_top - 36, x + 62, counter_top - 16, (245, 243, 238)))
    return _render(width, height, wall, rects)
