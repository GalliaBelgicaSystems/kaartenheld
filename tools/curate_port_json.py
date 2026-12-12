#!/usr/bin/env python3
"""Curate tools/level_editor/tilesets/port_city.json from the rebuilt sheet.

Rebuilt sheet (tools/rebuild_port_sheet.py): 25x5, 125 cells -- 71 base
cells (original order minus blanks) + 52 mirror/rotation variants + 2
ground spares. Def records already committed (ids referenced by
levels/*.json, walkable/category/glyph pinned by the TileType alias
rule) are carried over verbatim; only genuinely new labels get fresh
defs. Palette tags + color swatches are recomputed for every def by
pixel fit against the portcity ramps.
"""
import csv
import io
import json
import re
import sys
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parent.parent
SHEET = REPO / "assets" / "port_city_tile.png"
CSV = REPO / "assets" / "port-city-tileset-description.csv"
OUT_JSON = REPO / "tools" / "level_editor" / "tilesets" / "port_city.json"
PNG_DIR = REPO / "tools" / "level_editor" / "public" / "tiles" / "port_city"

# Hardcoded mirror of the PORTCITY section of assets/palette.txt
# (single source; palette_compiler.py owns the file).
RAMPS = {
    "portcity1": ["#efde52", "#efde52", "#519bf7"],
    "portcity2": ["#519bf7", "#2672d0", "#b29154", "#99793d"],
    "portcity3": ["#b6b6b6", "#b29154", "#99793d", "#645233"],
    "portcity4": ["#79643e", "#645233", "#41341d", "#000000"],
    "portcity5": ["#efde52", "#645233", "#41341d", "#000000"],
    "portcity6": ["#b6b6b6", "#a5a19b", "#519bf7", "#efde52"],
    "portcity7": ["#ffffff", "#519bf7", "#79643e", "#645233"],
}


def slugify(text):
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def main():
    img = Image.open(SHEET).convert("RGB")
    cols, rows = img.size[0] // 8, img.size[1] // 8
    assert (cols, rows) == (25, 5), (cols, rows)
    with open(CSV, newline="") as f:
        csv_rows = list(csv.reader(io.StringIO(f.read())))
    assert len(csv_rows) == rows
    for i, r in enumerate(csv_rows):
        assert len(r) == cols, (i, len(r))

    old = {t["label"]: t for t in
           json.loads(OUT_JSON.read_text())["tiles"]}

    def cell_colors(x, y):
        return {"#%02x%02x%02x" % p
                for p in img.crop((x * 8, y * 8, x * 8 + 8, y * 8 + 8)).getdata()}

    def best_ramp(x, y):
        cols_fit = cell_colors(x, y)
        best, bestn = "portcity1", -1
        for rn, ramp in RAMPS.items():
            n = len(cols_fit & set(ramp))
            if n > bestn:
                best, bestn = rn, n
        return best

    def swatch(x, y):
        px = list(img.crop((x * 8, y * 8, x * 8 + 8, y * 8 + 8)).getdata())
        return "#%02x%02x%02x" % (
            sum(p[0] for p in px) // 64, sum(p[1] for p in px) // 64,
            sum(p[2] for p in px) // 64)

    tiles = []
    by_label = {}
    vram = []
    for idx in range(cols * rows):
        x, y = idx % cols, idx // cols
        lab = csv_rows[y][x].strip()
        if lab not in by_label:
            if lab in old and lab != "sail-closed boat up bottom center":
                t = dict(old[lab])
                # Positional constant must be stable: carried defs keep
                # their original first-cell index.
                assert t["gb_constant"] == "TILE_PORT_CITY_%02d" % idx, \
                    (lab, t["gb_constant"], idx)
            else:
                # Fresh def (variant or typo-fixed base): solid terrain
                # by construction -- assert the inference agrees.
                assert "floor" not in lab, lab
                assert "exit" not in lab, lab
                assert "walkable" not in lab, lab
                slug = slugify(lab)
                did = "port_city_" + slug
                n = 2
                taken = {t["id"] for t in tiles}
                while did in taken:
                    did = "port_city_%s_%d" % (slug, n)
                    n += 1
                t = {"id": did, "label": lab,
                     "gb_constant": "TILE_PORT_CITY_%02d" % idx,
                     "walkable": False, "color": "#000000", "ascii": "#",
                     "image_url": "/tiles/port_city/%s.png" % did,
                     "category": "terrain"}
            t["palette"] = best_ramp(x, y)
            t["color"] = swatch(x, y)
            img.crop((x * 8, y * 8, x * 8 + 8, y * 8 + 8)).save(
                PNG_DIR / (t["id"] + ".png"))
            tiles.append(t)
            by_label[lab] = t
        e = {"x": x, "y": y, "index": idx, "tile": by_label[lab]["id"]}
        if lab == "door":
            e["exit"] = True
        vram.append(e)

    exits = [e for e in vram if e.get("exit")]
    assert len(exits) == 1 and exits[0]["index"] == 28, exits
    assert by_label["door"]["walkable"], "door must be walkable"

    keep = {t["id"] + ".png" for t in tiles}
    for f in PNG_DIR.iterdir():
        if f.name not in keep:
            f.unlink()

    out = {"id": "port_city", "label": "Port City",
           "gb_tileset_kind": "WORLD_TILESET_PORT_CITY", "indexed": True,
           "tiles": tiles,
           "vram_block": {"palette": "auto",
                          "source_sheet": "assets/port_city_tile.png",
                          "tiles": vram}}
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    print("curated %d defs, %d placements" % (len(tiles), len(vram)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
