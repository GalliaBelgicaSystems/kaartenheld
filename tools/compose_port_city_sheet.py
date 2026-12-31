#!/usr/bin/env python3
"""Compose assets/port_city_composed.png (16x6, 96 tiles) from the artist's
16x5 working sheet assets/port_city_tile.png.

Keeps assets/port_city_tile.png untouched as the artist source:
  - slots 0..76  : copied verbatim (0..70 original base + 71..76 6 new tiles)
  - slots 77..79 : ground-tile (0,0) spares (replacing blank white padding)
  - slots 80..83 : ground-tile (0,0) reserved padding (VRAM 208..211 are
                   time-shared with UI_TILE_STATUS_* overworld HUD icons)
  - slots 84..90 : 7 horizontally mirrored boat/sail variants from base
                   indices (56, 58, 60, 62, 64, 66, 68)
  - slots 91..95 : ground-tile (0,0) spares to fill 16x6 = 96 tiles
"""
from pathlib import Path
from PIL import Image

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "assets" / "port_city_tile.png"
OUT = REPO / "assets" / "port_city_composed.png"

TILE = 8
COLS = 16
SRC_ROWS = 5
OUT_ROWS = 6

# Base sheet indices -> composed slot for the 7 used horizontally mirrored
# boat & sail variants.
MIRRORS = [
    (56, 84),  # (8,3)  boat up left original
    (58, 85),  # (10,3) sail up original
    (60, 86),  # (12,3) sail up bottom original
    (62, 87),  # (14,3) boat up bottom left original
    (64, 88),  # (0,4)  boat up bottom2 left original
    (66, 89),  # (2,4)  sail-closed up original
    (68, 90),  # (4,4)  sail-closed up bottom original
]


def crop_cell(img, idx):
    x, y = (idx % COLS) * TILE, (idx // COLS) * TILE
    return img.crop((x, y, x + TILE, y + TILE))


def paste_cell(img, idx, tile):
    x, y = (idx % COLS) * TILE, (idx // COLS) * TILE
    img.paste(tile, (x, y))


def main():
    src = Image.open(SRC).convert("RGB")
    cols, rows = src.size[0] // TILE, src.size[1] // TILE
    assert (cols, rows) == (COLS, SRC_ROWS), (cols, rows)

    ground = crop_cell(src, 0)
    out = Image.new("RGB", (COLS * TILE, OUT_ROWS * TILE))

    # Fill everything with ground spare first (covers 77..83 and 91..95).
    for idx in range(COLS * OUT_ROWS):
        paste_cell(out, idx, ground)

    # Copy base + 6 new artist tiles (slots 0..76).
    for idx in range(77):
        paste_cell(out, idx, crop_cell(src, idx))

    # Place the 7 horizontally mirrored boat/sail variants (slots 84..90).
    for src_idx, dst_idx in MIRRORS:
        mirrored = crop_cell(src, src_idx).transpose(Image.FLIP_LEFT_RIGHT)
        paste_cell(out, dst_idx, mirrored)

    out.save(OUT)
    print("wrote %s (%dx%d, %d tiles)" % (OUT.relative_to(REPO), COLS, OUT_ROWS, COLS * OUT_ROWS))


if __name__ == "__main__":
    main()
