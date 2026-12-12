#!/usr/bin/env python3
"""Rebuild the Port City sheet with mirrored/rotated variants.

Input:  assets/port_city_tile.png (16x5) + assets/port-city-tileset-description.csv
Rules (confirmed):
  - '<base> original'  -> keep + horizontal mirror '<base> mirrored'
  - '<a> up <b>'        -> keep + 90CW '<a> right <b>' + 180 '<a> down <b>'
                           + 270CCW '<a> left <b>'
  - typo fix: 'sailed-clodes' -> 'sail-closed'
  - blank cells (row5 c7-15) are dropped
Output: assets/port_city_tile.png (25x5, 125 cells) + matching CSV.
"""
import csv
import io
import re
import sys
from pathlib import Path
from PIL import Image

REPO = Path(__file__).resolve().parent.parent
ASSETS = REPO / "assets"
SHEET = ASSETS / "port_city_tile.png"
CSV = ASSETS / "port-city-tileset-description.csv"

UP = re.compile(r"\bup\b")
ORIG = re.compile(r" original$")
TYPO = "sailed-clodes"


def fix(label):
    return label.replace(TYPO, "sail-closed")


def main():
    img = Image.open(SHEET).convert("RGB")
    cols, rows = img.size[0] // 8, img.size[1] // 8
    assert (cols, rows) == (16, 5), (cols, rows)
    with open(CSV, newline="") as f:
        csv_rows = list(csv.reader(io.StringIO(f.read())))
    assert len(csv_rows) == rows, len(csv_rows)
    for i, r in enumerate(csv_rows):
        assert len(r) == cols, (i, len(r))

    cells = []  # (label, Image) in scan order
    for y in range(rows):
        for x in range(cols):
            cells.append((csv_rows[y][x].strip(),
                          img.crop((x * 8, y * 8, x * 8 + 8, y * 8 + 8))))

    # Drop blank padding cells (must be pure white).
    # Drop blank padding cells (must be pure white). Expect exactly the
    # nine row-5 tail cells.
    keep = []
    dropped = []
    for i, (lab, tile) in enumerate(cells):
        px = set(tile.getdata())
        if len(px) == 1 and (255, 255, 255) in px:
            dropped.append(i)
            continue
        keep.append((lab, tile))
    print("base cells kept: %d, blank dropped: %d" % (len(keep), len(dropped)))
    assert len(keep) == 71, len(keep)
    assert dropped == list(range(71, 80)), dropped

    # Validate denominations.
    # Every variant source must be solid terrain (no floor/exit words,
    # so the generated defs stay non-walkable like the bases). Labels
    # carrying 'original' must carry it trailing (mirror rule).
    for lab, _ in keep:
        if "original" in lab:
            assert ORIG.search(lab), lab
        if UP.search(lab) or ORIG.search(lab):
            assert "floor" not in lab and "exit" not in lab, lab

    out_cells = list(keep)  # base cells first, original order
    variants = []  # (label, Image)
    for lab, tile in keep:
        lab = fix(lab)
        is_orig = bool(ORIG.search(lab))
        is_up = bool(UP.search(lab))
        if is_orig:
            base = ORIG.sub("", lab)
            variants.append((base + " mirrored",
                             tile.transpose(Image.FLIP_LEFT_RIGHT)))
        if is_up:
            right = UP.sub("right", lab, count=1)
            down = UP.sub("down", lab, count=1)
            left = UP.sub("left", lab, count=1)
            variants.append((right, tile.transpose(Image.ROTATE_270)))
            variants.append((down, tile.transpose(Image.ROTATE_180)))
            variants.append((left, tile.transpose(Image.ROTATE_90)))
    print("variants: %d (mirrors + right/down/left rotations)" % len(variants))
    assert len(variants) == 52, len(variants)

    # Relabel base cells with typo fix as well.
    out_cells = [(fix(lab), tile) for lab, tile in out_cells]
    # Base labels repeat legitimately (ground floor x28 reuses one def);
    # only first occurrences plus variant labels must be unique.
    seen = set()
    for lab, tile in out_cells:
        seen.add(lab)  # set: duplicates collapse by design
    for lab, tile in variants:
        assert lab not in seen, "variant collides: %s" % lab
        seen.add(lab)

    all_cells = out_cells + variants
    assert len(all_cells) == 123, len(all_cells)

    # New sheet: 25 cols x 5 rows (125 slots, 2 spare blanks at the end
    # reusing the ground def -- never rendered, never mapped).
    NCOLS, NROWS = 25, 5
    spare = NCOLS * NROWS - len(all_cells)
    assert spare == 2, spare
    ground = next(t for l, t in out_cells if l == "ground floor")
    all_cells += [("ground floor", ground)] * spare
    sheet = Image.new("RGB", (NCOLS * 8, NROWS * 8), (255, 255, 255))
    new_csv = []
    for i, (lab, tile) in enumerate(all_cells):
        x, y = i % NCOLS, i // NCOLS
        sheet.paste(tile, (x * 8, y * 8))
        if x == 0:
            new_csv.append([])
        new_csv[y].append(lab)
    assert len(new_csv) == NROWS and all(len(r) == NCOLS for r in new_csv)
    sheet.save(SHEET)
    with open(CSV, "w", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_MINIMAL)
        for row in new_csv:
            w.writerow(row)
    print("wrote %s (%dx%d) + %s (%d rows)" % (SHEET, NCOLS, NROWS, CSV, NROWS))


if __name__ == "__main__":
    sys.exit(main())
