#!/usr/bin/env python3
"""Deterministically reload Boss tiles from source sheets into curated PNGs.

Source of truth: `assets/combat-tile.png` +
`assets/combat-tileset-description.csv` (combat Boss art) and
`assets/sprites.png` + `assets/sprites-tileset-description.csv`
(overworld Boss art, consumed by BOTH the actors tileset
`actors_boss_*` and the enemies tileset `boss_ow_*`).

Curated outputs (`tools/level_editor/public/tiles/<set>/*.png` plus the
`color` swatch in `tools/level_editor/tilesets/<set>.json`) are DERIVED:
rerunning this script reproduces them byte-identically.  Every other JSON
field (`gb_constant`, `walkable`, `category`, `ascii`, `image_url`) is
curated and left untouched.

Canonical-sheet rule: `assets/sprites.png` is the ONLY overworld source.
`assets/actor-sprites.png` was removed ("removed unneeded actors"); this
script fails loudly if it ever reappears so the twin-sheet drift cannot
silently return.

Cell maps below are explicit (col, row) sheet coordinates cross-checked at
runtime against the CSV label (`tileset_id + slug == tile id`), so a sheet
re-layout fails loudly instead of slicing the wrong art.

Usage (inside nix develop for Pillow):
    python3 tools/level_editor/reload_boss_tiles.py
    python3 tools/level_editor/reload_boss_tiles.py --check   # nonzero on drift
"""
import argparse
import csv
import io
import json
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from import_tileset import slugify, crop_tile_with_transparency

TILE_SIZE = 8
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

COMBAT_SHEET = os.path.join(REPO_ROOT, "assets", "combat-tile.png")
COMBAT_CSV = os.path.join(REPO_ROOT, "assets", "combat-tileset-description.csv")
SPRITES_SHEET = os.path.join(REPO_ROOT, "assets", "sprites.png")
SPRITES_CSV = os.path.join(REPO_ROOT, "assets", "sprites-tileset-description.csv")
REMOVED_TWIN = os.path.join(REPO_ROOT, "assets", "actor-sprites.png")

# (col, row, combat tile id). Row 2 cols 6-14 = live 3x3 Boss; row 4
# cols 3-5 = glow-eyes variants (excluded from the ROM LAYOUT: 5 colors,
# over the 2bpp budget; reloaded for the editor only).
COMBAT_MAP = [
    (6, 2, "combat_bottom_left_boss"),
    (7, 2, "combat_bottom_middle_boss"),
    (8, 2, "combat_bottom_right_boss"),
    (9, 2, "combat_left_middle_boss"),
    (10, 2, "combat_middle_center_boss"),
    (11, 2, "combat_middle_right_boss"),
    (12, 2, "combat_top_left_boss"),
    (13, 2, "combat_top_middle_boss"),
    (14, 2, "combat_top_right_boss"),
    (3, 4, "combat_left_middle_boss_2"),
    (4, 4, "combat_middle_center_boss_2"),
    (5, 4, "combat_middle_right_boss_2"),
]

# (col, row, combat tile id). Card-menu material icons (row 6, 0-based
# row 5): the generic material ingot plus the wood-material log.  Both
# render as menu OAM (never BG), tinted per card material at runtime
# via the inventory1-4 OBJ alias ramps (tools/palette_slots.json).
MATERIAL_MAP = [
    (9, 5, "combat_material_icon"),
    (10, 5, "combat_wood_material_icon"),
]

# (col, row, actors tile id, enemies tile id or None). Non-2 set feeds both
# tilesets (slime-lord OW); the _2 set exists only in actors/.
OW_MAP = [
    (10, 0, "actors_boss_top_left_corner", "boss_ow_tl"),
    (11, 0, "actors_boss_top_right_corner", "boss_ow_tr"),
    (10, 1, "actors_boss_bottom_left_corner", "boss_ow_bl"),
    (11, 1, "actors_boss_bottom_right_corner", "boss_ow_br"),
    (8, 1, "actors_boss_top_left_corner_2", None),
    (9, 1, "actors_boss_top_right_corner_2", None),
    (8, 2, "actors_boss_bottom_left_corner_2", None),
    (9, 2, "actors_boss_bottom_right_corner_2", None),
]

# (col, row, actors tile id). Element-rider status icons (OAM HUD): the
# combat_top_right_*_card BG tiles are gone; these sprites.png cells are
# the replacement (battle top-right OAM, one per selected-card element).
RIDER_MAP = [
    (3, 2, "actors_rider_fire"),
    (4, 2, "actors_rider_ice"),
    (5, 2, "actors_rider_poison"),
]

# (col, row, actors tile id). AP-cost pips (OAM HUD): the one/two/three
# ap sprites.png cells are the battle top-left OAM, one per hand card,
# selected by its energy cost (cost 0 shows none). Four/five ap (row 3
# cols 6-7) cover the mythril bow's 5 AP cost.
AP_MAP = [
    (10, 2, "actors_one_ap"),
    (11, 2, "actors_two_ap"),
    (0, 3, "actors_three_ap"),
    (6, 3, "actors_four_ap"),
    (7, 3, "actors_five_ap"),
]

# (col, row, actors tile id). Battle OAM mark glyphs (! and ?), same
# pipeline as the AP pips above (reserved for card/actor markers).
MARK_MAP = [
    (1, 3, "actors_exclamation_point"),
    (2, 3, "actors_question_mark"),
]

# (col, row, actors tile id). Town wizard (cell 1, 1) + walk bob frame (cell 9, 3).
WIZARD_MAP = [
    (1, 1, "actors_wizard"),
    (9, 3, "actors_wizard_walk"),
]

# (col, row, actors tile id). Additional editor actors/NPCs/objects imported
# from assets/sprites.png matching assets/sprites-tileset-description.csv.
EXTRA_ACTORS_MAP = [
    (6, 2, "actors_slime_knight_frame1"),
    (7, 2, "actors_slime_knight_frame2"),
    (3, 3, "actors_rider_health"),
    (4, 3, "actors_slime_knight_idle"),
    (5, 3, "actors_hero_idle_2"),
    (8, 3, "actors_arrow_hour_time"),
    (10, 3, "actors_guy_with_wooden_leg"),
    (11, 3, "actors_woman_long_dress"),
    (0, 4, "actors_kid"),
    (1, 4, "actors_kid_girl"),
    (2, 4, "actors_whore"),
    (3, 4, "actors_guy_2"),
]

# (col, row, combat tile id). Card-cursor arrows: the single
# combat_arrow_pointing_up split into light (unselected cursor) and dark
# (cursor sitting on an already-selected card).  The X icon (col 8, row 5)
# is the ring power-slot glyph: rings are jokers (no fixed value), so the
# middle row shows X while the floor row keeps the remaining-uses counter.
ARROW_MAP = [
    (1, 1, "combat_arrow_pointing_up_dark"),
    (15, 4, "combat_arrow_pointing_up_light"),
    (8, 5, "combat_x_icon"),
]

# (col, row, combat tile id). The 6-arrows-left floor glyph (row 7,
# 0-based row 6): 1-AP wood bows hold 6 arrows per battle
# (LOOT_BOW_USES_FROM_AP = 7 - AP), so the uses ladder runs 0..6 and the
# font-digit fallback in ui_battle_content.c never fires for bows.
ARROWS6_MAP = [
    (0, 6, "combat_6_arrows_left"),
]

# (col, row, enemies tile id). Town dogs: sheet truth (tan art) refreshes
# the curated public PNGs the enemy sheet composes.  The ring icon cell
# (7,4) is DELIBERATELY absent: its sheet art is under artist review
# (green gem vs counters), so the ROM keeps shipping the curated file
# until the sheet settles -- adding it here would silently recolor ROM art.
DOG_MAP = [
    (4, 1, "dog_f0"),
    (5, 1, "dog_f1"),
]

# (col, row, combat tile id). Slime-knight battle art (3x2): row 6
# (0-based row 5) of assets/combat-tile.png.
KNIGHT_COMBAT_MAP = [
    (0, 5, "combat_top_left_slime_knight"),
    (1, 5, "combat_top_middle_slime_knight"),
    (2, 5, "combat_top_right_slime_knight"),
    (3, 5, "combat_bottom_left_slime_knight"),
    (4, 5, "combat_bottom_middle_slime_knight"),
    (5, 5, "combat_bottom_right_slime_knight"),
]

# (col, row, enemies tile id). Slime-knight overworld frames: row 3
# (0-based row 2) of assets/sprites.png, plus the idle stance (row 4,
# 0-based row 3) added with the sprite refresh.
KNIGHT_OW_MAP = [
    (6, 2, "slime_knight_frame1"),
    (7, 2, "slime_knight_frame2"),
    (4, 3, "slime_knight_idle"),
]

# (col, row, combat tile id). Card-menu rider icons + the menu cursor
# (row 6, 0-based row 5): dedicated 8x8 menu art replacing the recycled
# sprite cells for the BG rider cells (centered by construction) and the
# finger cursor that replaces the '>' / '^' glyphs.  Composed into
# assets/menu_icons.png by tools/compose_menu_icons.py.
MENU_MAP = [
    (11, 5, "combat_fire_icon_menu"),
    (12, 5, "combat_ice_icon_menu"),
    (13, 5, "combat_poison_icon_menu"),
    (14, 5, "combat_health_icon_menu"),
    (15, 5, "combat_finger_pointing_right_cursor_menu"),
]

# Curated tile id -> (tileset json path, png dir).
TILESET_OF = {}
for _tid in [t for _, _, t in COMBAT_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/combat.json",
                        "tools/level_editor/public/tiles/combat")
for _tid in [t for _, _, t in ARROW_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/combat.json",
                        "tools/level_editor/public/tiles/combat")
for _tid in [t for _, _, t in ARROWS6_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/combat.json",
                        "tools/level_editor/public/tiles/combat")
for _tid in [t for _, _, t in RIDER_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/actors.json",
                        "tools/level_editor/public/tiles/actors")
for _tid in [t for _, _, t in AP_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/actors.json",
                        "tools/level_editor/public/tiles/actors")
for _tid in [t for _, _, t in MARK_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/actors.json",
                        "tools/level_editor/public/tiles/actors")
for _tid in [t for _, _, t in WIZARD_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/actors.json",
                        "tools/level_editor/public/tiles/actors")
for _tid in [t for _, _, t in EXTRA_ACTORS_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/actors.json",
                        "tools/level_editor/public/tiles/actors")
for _tid in [t for _, _, t in DOG_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/enemies.json",
                        "tools/level_editor/public/tiles/enemies")
for _tid in [t for _, _, t in KNIGHT_COMBAT_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/combat.json",
                        "tools/level_editor/public/tiles/combat")
for _tid in [t for _, _, t in MATERIAL_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/combat.json",
                        "tools/level_editor/public/tiles/combat")
for _tid in [t for _, _, t in MENU_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/combat.json",
                        "tools/level_editor/public/tiles/combat")
for _tid in [t for _, _, t in KNIGHT_OW_MAP]:
    TILESET_OF[_tid] = ("tools/level_editor/tilesets/enemies.json",
                        "tools/level_editor/public/tiles/enemies")
for _, _, _aid, _eid in OW_MAP:
    TILESET_OF[_aid] = ("tools/level_editor/tilesets/actors.json",
                        "tools/level_editor/public/tiles/actors")
    if _eid is not None:
        TILESET_OF[_eid] = ("tools/level_editor/tilesets/enemies.json",
                            "tools/level_editor/public/tiles/enemies")


def load_csv_grid(path):
    with open(path, newline="") as f:
        return list(csv.reader(io.StringIO(f.read())))


def cell_color(img_rgba):
    opaque = [p for p in img_rgba.getdata() if p[3] > 0]
    if opaque:
        return "#%02x%02x%02x" % (
            sum(p[0] for p in opaque) // len(opaque),
            sum(p[1] for p in opaque) // len(opaque),
            sum(p[2] for p in opaque) // len(opaque))
    return "#000000"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true",
                        help="Do not write; exit nonzero if output differs")
    args = parser.parse_args()

    if os.path.exists(REMOVED_TWIN):
        print("ERROR: %s exists: actor-sprites.png was removed;"
              " sprites.png is the canonical OW sheet" % REMOVED_TWIN,
              file=sys.stderr)
        return 1

    combat_img = Image.open(COMBAT_SHEET)
    sprites_img = Image.open(SPRITES_SHEET)
    combat_csv = load_csv_grid(COMBAT_CSV)
    sprites_csv = load_csv_grid(SPRITES_CSV)

    jobs = []  # (sheet_img, col, row, csv_label_expected, tile_id)
    for col, row, tid in COMBAT_MAP:
        label = combat_csv[row][col].strip()
        assert "combat_" + slugify(label) == tid, \
            "combat (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((combat_img, col, row, tid))
    for col, row, aid, eid in OW_MAP:
        label = sprites_csv[row][col].strip()
        assert "actors_" + slugify(label) == aid, \
            "sprites (%d,%d) label %r does not slug to %s" % (col, row, label, aid)
        jobs.append((sprites_img, col, row, aid))
        if eid is not None:
            jobs.append((sprites_img, col, row, eid))
    for col, row, tid in RIDER_MAP:
        label = sprites_csv[row][col].strip()
        assert "actors_" + slugify(label) == tid, \
            "sprites (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in AP_MAP:
        label = sprites_csv[row][col].strip()
        assert "actors_" + slugify(label) == tid, \
            "sprites (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in MARK_MAP:
        label = sprites_csv[row][col].strip()
        assert "actors_" + slugify(label) == tid, \
            "sprites (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in WIZARD_MAP:
        label = sprites_csv[row][col].strip()
        assert "actors_" + slugify(label) == tid, \
            "sprites (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in EXTRA_ACTORS_MAP:
        label = sprites_csv[row][col].strip()
        assert "actors_" + slugify(label) == tid, \
            "sprites (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in DOG_MAP:
        label = sprites_csv[row][col].strip()
        assert "dog" in slugify(label), \
            "sprites (%d,%d) label %r is not a dog cell" % (col, row, label)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in KNIGHT_COMBAT_MAP:
        label = combat_csv[row][col].strip()
        assert "combat_" + slugify(label) == tid, \
            "combat (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((combat_img, col, row, tid))
    for col, row, tid in KNIGHT_OW_MAP:
        label = sprites_csv[row][col].strip()
        assert "slime_knight" in slugify(label), \
            "sprites (%d,%d) label %r is not a slime-knight cell" % (col, row, label)
        jobs.append((sprites_img, col, row, tid))
    for col, row, tid in ARROW_MAP:
        label = combat_csv[row][col].strip()
        assert "combat_" + slugify(label) == tid, \
            "combat (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((combat_img, col, row, tid))
    for col, row, tid in ARROWS6_MAP:
        label = combat_csv[row][col].strip()
        assert "combat_" + slugify(label) == tid, \
            "combat (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((combat_img, col, row, tid))
    for col, row, tid in MATERIAL_MAP:
        label = combat_csv[row][col].strip()
        assert "combat_" + slugify(label) == tid, \
            "combat (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((combat_img, col, row, tid))
    for col, row, tid in MENU_MAP:
        label = combat_csv[row][col].strip()
        assert "combat_" + slugify(label) == tid, \
            "combat (%d,%d) label %r does not slug to %s" % (col, row, label, tid)
        jobs.append((combat_img, col, row, tid))

    # Load each touched manifest once.
    manifests = {}
    for _, _, _, tid in jobs:
        js, _ = TILESET_OF[tid]
        if js not in manifests:
            with open(os.path.join(REPO_ROOT, js), encoding="utf-8") as f:
                manifests[js] = json.load(f)

    changed, drift = [], []
    for sheet, col, row, tid in jobs:
        js, pngdir = TILESET_OF[tid]
        left, upper = col * TILE_SIZE, row * TILE_SIZE
        fresh = crop_tile_with_transparency(sheet, left, upper,
                                            left + TILE_SIZE, upper + TILE_SIZE)
        assert fresh.size == (TILE_SIZE, TILE_SIZE), \
            "%s: unexpected crop size %s" % (tid, fresh.size)
        png_path = os.path.join(REPO_ROOT, pngdir, tid + ".png")
        cur = Image.open(png_path).convert("RGBA") if os.path.exists(png_path) else None
        if cur is not None and cur.size != (TILE_SIZE, TILE_SIZE):
            print("ERROR: %s: curated PNG is %s, expected 8x8;"
                  " refusing to change dimensions by reload" % (png_path, cur.size),
                  file=sys.stderr)
            return 1
        if cur is None or cur.tobytes() != fresh.tobytes():
            if args.check:
                drift.append(tid)
            else:
                fresh.save(png_path)
                changed.append(tid)
        # Color swatch follows the pixels (curated fields untouched).
        entry = next((t for t in manifests[js]["tiles"] if t["id"] == tid), None)
        if entry is None:
            print("ERROR: %s: tile id %r not in manifest" % (js, tid), file=sys.stderr)
            return 1
        want = cell_color(fresh)
        if entry.get("color") != want:
            if args.check:
                drift.append(tid + ":color")
            else:
                entry["color"] = want
                changed.append(tid + ":color")

    if args.check:
        if drift:
            print("reload-boss-tiles --check: %d drifted item(s):" % len(drift))
            for d in drift:
                print("  %s" % d)
            return 1
        print("reload-boss-tiles --check: clean (%d PNGs + swatches in sync)." % len(jobs))
        return 0

    for js, manifest in manifests.items():
        with open(os.path.join(REPO_ROOT, js), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
            f.write("\n")
    if not changed:
        print("reload-boss-tiles: no changes; curated tiles already in sync.")
    else:
        print("reload-boss-tiles: %d updated item(s):" % len(changed))
        for c in changed:
            print("  %s" % c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
