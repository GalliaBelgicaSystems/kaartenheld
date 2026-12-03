#!/usr/bin/env python3
"""Render Eagle dungeon room layouts as review PNGs (artist eyeball aid).

Reads levels/dungeon_eagle_room_*.json and pastes the curated editor tile
PNGs (tools/level_editor/public/tiles/cryos_dungeon/) cell by cell, scaled
4x with nearest-neighbor. Layout-only rooms: terrain exactly as authored,
no enemies/items/bosses.

Usage: python3 tools/render_dungeon_rooms.py (inside nix develop).
Output: screenshots/review/dungeon-eagle-room-<N>.png (1..17)
"""
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[1]
LEVELS_DIR = REPO_ROOT / "levels"
TILES_DIR = REPO_ROOT / "tools" / "level_editor" / "public" / "tiles" / "cryos_dungeon"
OUT_DIR = REPO_ROOT / "screenshots" / "review"
SCALE = 4

ENEMY_COLORS = {
    "kobold": (224, 48, 48, 255),
    "bat": (224, 160, 48, 255),
    "slime": (48, 192, 48, 255),
}

ROOM_IDS = ["dungeon_eagle_room_%d" % n for n in range(1, 18)]


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = {}

    def tile_img(ref):
        prefix, tile_id = ref.split(".", 1)
        assert prefix == "cryos_dungeon", ref
        if tile_id not in cache:
            p = TILES_DIR / ("%s.png" % tile_id)
            if not p.exists():
                print("MISSING TILE PNG: %s" % p, file=sys.stderr)
                return None
            cache[tile_id] = Image.open(p).convert("RGBA")
        return cache[tile_id]

    for rid in ROOM_IDS:
        lvl = json.loads((LEVELS_DIR / ("%s.json" % rid)).read_text(encoding="utf-8"))
        terrain = lvl["layers"]["terrain"]
        h, w = len(terrain), len(terrain[0])
        canvas = Image.new("RGBA", (w * 8, h * 8), (0, 0, 0, 255))
        missing = 0
        for y, row in enumerate(terrain):
            for x, ref in enumerate(row):
                cell = tile_img(ref)
                if cell is None:
                    missing += 1
                    continue
                canvas.paste(cell, (x * 8, y * 8), cell)
        if missing:
            print("%s: %d missing tiles" % (rid, missing), file=sys.stderr)
            return 1
        draw = ImageDraw.Draw(canvas)
        for o in lvl.get("objects", []):
            if o.get("type") != "enemy":
                continue
            et = o.get("properties", {}).get("enemy_type", "")
            color = ENEMY_COLORS.get(et)
            if color is None:
                continue
            x0, y0 = o["position"]["x"] * 8, o["position"]["y"] * 8
            draw.ellipse([x0 + 1, y0 + 1, x0 + 6, y0 + 6],
                         fill=color, outline=(0, 0, 0, 255))
        out = OUT_DIR / ("dungeon-eagle-room-%d.png" % int(rid.rsplit("_", 1)[1]))
        canvas.resize((w * 8 * SCALE, h * 8 * SCALE), Image.NEAREST).save(out)
        print("saved %s (%dx%d cells)" % (out.relative_to(REPO_ROOT), w, h))


if __name__ == "__main__":
    sys.exit(main() or 0)
