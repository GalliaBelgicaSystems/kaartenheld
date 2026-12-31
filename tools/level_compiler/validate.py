#!/usr/bin/env python3
"""
validate.py - Level validator for Game Boy RPG Level Editor

Validates level JSON files against schemas and semantic game rules:
- Schema validation
- Tileset and semantic tile validity
- Map bounds and dimensions (<= 32x32, the renderer + tilemap-ring limit)
- Player spawn validity and collision
- Exit placement and target scene validity
- Object IDs uniqueness and placement
- Region bounds

Usage:
    python3 tools/level_compiler/validate.py levels/forest.json
    python3 tools/level_compiler/validate.py levels/*.json
"""

import sys
import os
import re
import json
import glob
from pathlib import Path

from scene_registry import (
    TEST_SCENE_ORDER, load_registry, is_level_file,
)
from collision import (
    ENTRY_KEYS, derive_collision, edge_link_report, effective_actor_flags,
    get_entry, main_spawn, neighbor_pairing_issues, edge_geometry_issues,
    point_exit_issues, resolve_entry_spawn, tunnel_id_valid, tunnel_issues,
    cell_tile_info, level_default_tile, unused_entry_warnings,
)

MAX_WORLD_WIDTH = 32
MAX_WORLD_HEIGHT = 32


def known_scene_names(registry=None):
    """Every sid an exit may legally target: registry scenes + TEST fixtures."""
    registry = registry or load_registry()
    return set(registry["scenes"]) | set(TEST_SCENE_ORDER)


def dialogue_id_names():
    """DIALOGUE_ID_* names from screens/dialogue/*.json (same assignment
    dialogue_compile.py uses).  Imported lazily: screen_compiler is a
    sibling package, and validate.py must stay importable without it."""
    tools_dir = Path(__file__).resolve().parent.parent
    if str(tools_dir / "screen_compiler") not in sys.path:
        sys.path.insert(0, str(tools_dir / "screen_compiler"))
    from dialogue_ids import dialogue_files, load_dialogue_json
    names = {}
    for path in dialogue_files():
        try:
            data = load_dialogue_json(path)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"ERROR: cannot read {path}: {exc}")
        name = "DIALOGUE_ID_" + data["_id"].upper()
        if name in names:
            raise SystemExit(
                f"ERROR: duplicate dialogue id '{data['_id']}' "
                f"({path} and {names[name]}).")
        names[name] = path.name
    return names


def validate_dialogue_refs(levels_dir=None):
    """Cross-references between dialogue content and its users.

    Errors (loud, with the fix): actor `dialogue` props and
    EVENT_ACTION_DIALOGUE args in src/game/events.c that name no dialogue
    JSON.  Warnings: dialogues no actor or event references (write-before-
    wire is normal authoring; the warning keeps dead content visible).
    Flags/events/scenarios stay LLM-driven — this checks references only.
    """
    import re
    errors, warnings = [], []
    known = dialogue_id_names()
    repo_root = Path(__file__).resolve().parent.parent.parent
    levels_dir = Path(levels_dir) if levels_dir else (repo_root / "levels")

    referenced = set()
    for path in sorted(levels_dir.glob("*.json")):
        if not is_level_file(path):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"Cannot read {path}: {exc}")
            continue
        for obj in data.get("objects", []):
            props = (obj.get("properties", {}) or {})
            dlg = props.get("dialogue", "")
            if not dlg:
                continue
            if not props.get("entity_id"):
                # Decoration object: the compiler emits no actor row, so
                # this text can never fire.  Warn, don't error (e.g. the
                # south campfire's flavor line predates entity wiring).
                warnings.append(
                    f"{path.name}/{obj.get('id')}: dialogue text on an "
                    f"entity-less object is unreachable (no actor row).")
                continue
            referenced.add(dlg)
            if dlg not in known:
                if not dlg.startswith("DIALOGUE_ID_"):
                    errors.append(
                        f"{path.name}/{obj.get('id')}: dialogue prop is raw "
                        f"text, not a dialogue id — the compiler emits it "
                        f"verbatim into C. Use a DIALOGUE_ID_* id (pick one "
                        f"in the editor's dialogue dropdown).")
                else:
                    errors.append(
                        f"{path.name}/{obj.get('id')}: unknown dialogue "
                        f"'{dlg}' — pick one in the editor's dialogue "
                        f"dropdown or add screens/dialogue/<id>.json.")

    events_c = repo_root / "src" / "game" / "events_content.c"
    try:
        events_text = events_c.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"Cannot read {events_c}: {exc}")
        events_text = ""
    for m in re.finditer(r"\b(DIALOGUE_ID_[A-Z0-9_]+)\b", events_text):
        name = m.group(1)
        referenced.add(name)
        if name not in known:
            errors.append(
                f"src/game/events.c references unknown dialogue '{name}' "
                f"— add screens/dialogue/<id>.json (LLM-driven).")

    for name in sorted(set(known) - referenced):
        warnings.append(
            f"Dialogue '{name}' is referenced by no actor or event.")
    return errors, warnings


def validate_shop_refs(levels_dir=None):
    """Actor `shop` props must name a real shop (screens/shops/<id>.json).

    A dangling id compiles fine but the ROM then stocks nothing at that
    NPC (game_shop_for_id returns NULL) — a silent content bug.  Errors
    only; unreferenced shops are allowed (write-before-wire)."""
    errors = []
    repo_root = Path(__file__).resolve().parent.parent.parent
    shops_dir = repo_root / "screens" / "shops"
    known = set()
    for p in shops_dir.glob("*.json"):
        try:
            known.add(int(p.stem))
        except ValueError:
            errors.append(f"{p.name}: shop filename must be a numeric id")
    levels_dir = Path(levels_dir) if levels_dir else (repo_root / "levels")
    for path in sorted(levels_dir.glob("*.json")):
        if not is_level_file(path):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"Cannot read {path}: {exc}")
            continue
        for obj in data.get("objects", []):
            props = (obj.get("properties", {}) or {})
            if "shop" not in props:
                continue
            try:
                sid = int(props["shop"])
            except (TypeError, ValueError):
                errors.append(
                    f"{path.name}/{obj.get('id')}: shop prop "
                    f"'{props['shop']}' is not a numeric shop id")
                continue
            if sid not in known:
                errors.append(
                    f"{path.name}/{obj.get('id')}: unknown shop id {sid} "
                    f"— add screens/shops/{sid}.json in the editor's Shop view")
    return errors


def validate_registry_consistency(levels_dir=None):
    """The registry and the levels/ directory must agree: every level file
    (minus registry.json) needs a registry entry, and every live entry
    needs its file.  Returns a list of error strings (empty = consistent).
    This is the loud failure that replaces the old lcc error for
    unregistered levels: fix = open the level in the editor and save it
    (the editor assigns the next scene id on first save)."""
    from pathlib import Path as _Path
    errors = []
    try:
        registry = load_registry()
    except SystemExit as exc:
        return [str(exc)]
    levels_dir = _Path(levels_dir) if levels_dir else (
        _Path(__file__).resolve().parent.parent.parent / "levels")
    files = {p.stem for p in levels_dir.glob("*.json") if is_level_file(p)}
    try:
        disk_ids = set()
        for stem in files:
            try:
                data = json.loads((levels_dir / f"{stem}.json").read_text(
                    encoding="utf-8"))
            except (OSError, ValueError) as exc:
                errors.append(f"Cannot read levels/{stem}.json: {exc}")
                continue
            if data.get("id", stem) != stem:
                errors.append(
                    f"levels/{stem}.json has id '{data.get('id')}' but the "
                    f"registry keys scenes by filename — rename the file or "
                    f"fix the id so they match.")
            else:
                disk_ids.add(stem)
    except OSError as exc:
        return [f"Cannot list {levels_dir}: {exc}"]
    retired = registry.get("retired", {})
    for sid in sorted(disk_ids - set(registry["scenes"])):
        if sid in retired:
            errors.append(
                f"Level '{sid}' has a RETIRED scene id (tombstoned, never "
                f"reused), but levels/{sid}.json still exists. Delete the "
                f"stale file — the editor's Map Info 'Clean retired orphans' "
                f"button removes every such file — then recompile.")
        else:
            errors.append(
                f"Level '{sid}' has no registry entry (no scene id assigned). "
                f"Open it in the editor and save it — the editor assigns the "
                f"next scene id on first save — then recompile.")
    for sid in sorted(set(registry["scenes"]) - disk_ids):
        errors.append(
            f"Registry lists '{sid}' but levels/{sid}.json is missing. "
            f"Restore the file from git, or retire the id properly.")
    return errors


def registry_warnings(levels_dir=None):
    """Non-fatal registry hygiene warnings (reserved for future checks; a
    retired id whose file still exists is now a hard error in
    validate_registry_consistency)."""
    return []


def load_tilesets(tilesets_dir=None):
    """Load all available tilesets from standard directories."""
    tilesets = {}
    search_dirs = []
    if tilesets_dir:
        search_dirs.append(Path(tilesets_dir))
    
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent.parent
    search_dirs.extend([
        repo_root / "tools" / "level_editor" / "tilesets",
        repo_root / "levels" / "tilesets",
        repo_root / "levels" / "schema"
    ])

    for sdir in search_dirs:
        if sdir.is_dir():
            for p in sdir.glob("*.json"):
                if "schema" in p.name:
                    continue
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if "id" in data and "tiles" in data:
                            tilesets[data["id"]] = data
                except Exception:
                    pass
    return tilesets


_KNOWN_ENTITY_IDS = None
_ENTITY_SPRITE_KINDS = None


def entity_sprite_kind(entity_id):
    """sprite_kind for an ENTITY_ID_* from screens/entity_types/*.json.

    Mirrors the data-driven fallback in compile.py resolve_sprite_kind:
    friendly NPCs authored in the editor (shopkeys, chest, ...) resolve
    their overworld sprite here without a hardcoded id list."""
    global _ENTITY_SPRITE_KINDS
    if _ENTITY_SPRITE_KINDS is None:
        _ENTITY_SPRITE_KINDS = {}
        tools_dir = Path(__file__).resolve().parent.parent
        for path in (tools_dir / ".." / "screens" / "entity_types").glob("*.json"):
            try:
                data = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            tid = data.get("id") or path.stem
            _ENTITY_SPRITE_KINDS["ENTITY_ID_" + str(tid).upper()] = data.get("sprite_kind")
    return _ENTITY_SPRITE_KINDS.get(entity_id)


def is_chest_sprite(obj):
    """True when compile.py would resolve this object to SPRITE_KIND_CHEST:
    a "chest" token in its sprite names, or its entity type's sprite_kind.
    (Boss tokens win over chest in compile.py; mirrored here.)"""
    props = obj.get("properties") or {}
    names = " ".join(str(f) for f in (obj.get("animation_frames") or []))
    names += " " + str(obj.get("overworld_sprite") or "")
    if "boss" in names:
        return False
    if "chest" in names:
        return True
    if props.get("entity_id") == "ENTITY_ID_SLIME_LORD":
        return False
    return entity_sprite_kind(props.get("entity_id", "")) == "chest"


_TILE_CONSTANTS = None


def _tile_const_values():
    """{TILE_* const name: value} parsed from src/world/world.h."""
    global _TILE_CONSTANTS
    if _TILE_CONSTANTS is None:
        repo_root = Path(__file__).resolve().parent.parent.parent
        try:
            text = (repo_root / "src" / "world" / "world.h").read_text()
        except OSError:
            text = ""
        _TILE_CONSTANTS = {
            m.group(1): int(m.group(2))
            for m in re.finditer(r"\b(TILE_[A-Z0-9_]+)\s*=\s*(\d+)", text)
        }
    return _TILE_CONSTANTS


def known_entity_ids():
    """ENTITY_ID_* names, derived from the entity-type registries
    (screens/enemy_types/*.json + screens/entity_types/*.json) — the same
    source entity_compile.py uses to generate the C header.  Adding a type
    in the editor makes it valid here with no C edit."""
    global _KNOWN_ENTITY_IDS
    if _KNOWN_ENTITY_IDS is None:
        tools_dir = Path(__file__).resolve().parent.parent
        if str(tools_dir / "screen_compiler") not in sys.path:
            sys.path.insert(0, str(tools_dir / "screen_compiler"))
        from entity_ids import entity_type_ids
        _KNOWN_ENTITY_IDS = {"ENTITY_ID_" + t.upper() for t in entity_type_ids()}
        _KNOWN_ENTITY_IDS.add("ENTITY_ID_PLAYER")
    return _KNOWN_ENTITY_IDS


_OBJ_RAMP_SLOTS_CACHE = None
_ARTIST_RAMPS_CACHE = None
_ENEMY_OW_PALETTES_CACHE = None


def _obj_ramp_slots():
    """{ramp: hardware slot} for the OBJ set, from tools/palette_slots.json
    (sets.obj plus aliases.obj).  Dev-owned slotmap, no build needed."""
    global _OBJ_RAMP_SLOTS_CACHE
    if _OBJ_RAMP_SLOTS_CACHE is None:
        repo_root = Path(__file__).resolve().parent.parent.parent
        data = json.loads((repo_root / "tools" / "palette_slots.json").read_text())
        sets = (data.get("sets") or {}).get("obj") or {}
        aliases = (data.get("aliases") or {}).get("obj") or {}
        out = {}
        for slot, ramp in sets.items():
            if slot == "_why":
                continue
            out[ramp] = int(slot)
        for ramp, slot in aliases.items():
            out[ramp] = int(slot)
        _OBJ_RAMP_SLOTS_CACHE = out
    return _OBJ_RAMP_SLOTS_CACHE


def _obj_default_ramps():
    """{slot: ramp} canonical defaults (sets.obj only, no aliases)."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    data = json.loads((repo_root / "tools" / "palette_slots.json").read_text())
    sets = (data.get("sets") or {}).get("obj") or {}
    return {int(slot): ramp for slot, ramp in sets.items() if slot != "_why"}


def _artist_ramps():
    """Real artist ramp names from assets/palette.txt (single source of
    truth for color rows; palette_slots.json only maps them to slots)."""
    global _ARTIST_RAMPS_CACHE
    if _ARTIST_RAMPS_CACHE is None:
        tools_dir = Path(__file__).resolve().parent.parent
        if str(tools_dir) not in sys.path:
            sys.path.insert(0, str(tools_dir))
        from palette_parse import parse_palette
        _, ramps = parse_palette()
        _ARTIST_RAMPS_CACHE = set(ramps)
    return _ARTIST_RAMPS_CACHE


def _enemy_ow_palettes():
    """{enemy-type id: overworld ramp} for types with shared overworld art
    (overworld.cells non-empty) -- the same types compile.py resolves to an
    OAM slot via resolve_enemy_ow().  Art-less types keep the legacy
    SPRITE_KIND path and use no OBJ ramp."""
    global _ENEMY_OW_PALETTES_CACHE
    if _ENEMY_OW_PALETTES_CACHE is None:
        repo_root = Path(__file__).resolve().parent.parent.parent
        out = {}
        for path in sorted((repo_root / "screens" / "enemy_types").glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            ow = data.get("overworld") or {}
            if ow.get("cells"):
                out[data.get("id", path.stem)] = ow.get("palette")
        _ENEMY_OW_PALETTES_CACHE = out
    return _ENEMY_OW_PALETTES_CACHE


def _object_ow_ramp(obj):
    """Overworld OBJ ramp for a level object, or None for the legacy
    SPRITE_KIND path.  Mirrors compile.py resolve_enemy_ow(): explicit
    properties.enemy_type wins, else the ENTITY_ID_X naming convention."""
    props = obj.get("properties") or {}
    want = props.get("enemy_type")
    if not want:
        ent = props.get("entity_id", "")
        if ent.startswith("ENTITY_ID_"):
            want = ent[len("ENTITY_ID_"):].lower()
    if not want:
        return None
    return _enemy_ow_palettes().get(want)


def validate_obj_palettes(level_data):
    """Per-map OBJ palette overrides (map.obj_palettes: slot -> ramp).

    Errors (build fails): not a dict, slot outside 0-7, value not an
    artist ramp name from assets/palette.txt.
    Warnings (build stays green, wrongness reported): a placed actor
    whose overworld ramp loses its hardware slot under this map's
    effective set -- the declared override wins and the loser renders
    in the winner's colors (today: the fixture merchant's coin rides
    the dog-red slot 6 in test_town/test_gamble).
    Returns (errors, warnings)."""
    errors = []
    warnings = []
    map_info = level_data.get("map") or {}
    raw = map_info.get("obj_palettes", None)
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return ["map.obj_palettes must be an object {slot: ramp}"], []
    ramps = _artist_ramps()
    overrides = {}
    for key, ramp in raw.items():
        try:
            slot = int(key)
        except (TypeError, ValueError):
            errors.append(f"map.obj_palettes key {key!r} is not a slot 0-7")
            continue
        if not 0 <= slot <= 7:
            errors.append(f"map.obj_palettes slot {slot} is outside 0-7")
            continue
        if not isinstance(ramp, str) or not ramp:
            errors.append(f"map.obj_palettes slot {slot} must name an artist ramp, got {ramp!r}")
            continue
        if ramp not in ramps:
            errors.append(f"map.obj_palettes slot {slot}: unknown OBJ ramp '{ramp}' (assets/palette.txt)")
            continue
        if slot in overrides:
            errors.append(f"map.obj_palettes slot {slot} declared twice")
            continue
        overrides[slot] = ramp
    if errors:
        return errors, warnings
    slot_of_ramp = _obj_ramp_slots()
    for slot, ramp in overrides.items():
        # A ramp already assigned to a hardware slot must be overridden in
        # that same slot: OAM attrs resolve through palette_slots.json
        # (battle_compile), so programming it elsewhere leaves the sprite
        # on the canonical slot with the wrong colors. Unslotted ramps
        # (future new colors) are the point of the system: any slot goes.
        if ramp in slot_of_ramp and slot_of_ramp[ramp] != slot:
            errors.append(
                f"map.obj_palettes slot {slot}: ramp '{ramp}' is assigned to "
                f"slot {slot_of_ramp[ramp]} in tools/palette_slots.json, not "
                f"slot {slot} (OAM attrs still resolve to slot "
                f"{slot_of_ramp[ramp]})")
    if errors:
        return errors, warnings
    default_for_slot = _obj_default_ramps()
    for obj in level_data.get("objects", []) or []:
        pal = _object_ow_ramp(obj)
        if not pal or pal not in slot_of_ramp:
            continue  # legacy sprite path, or owned by battle_compile's ramp check
        slot = slot_of_ramp[pal]
        effective = overrides.get(slot, default_for_slot.get(slot))
        if effective != pal:
            winners = sorted({o.get("id") for o in level_data.get("objects", []) or []
                              if _object_ow_ramp(o) == effective})
            if slot in overrides:
                # The trade was declared on this map: report it, don't
                # prescribe declaring it.
                warnings.append(
                    f"Object '{obj.get('id')}' needs OBJ ramp '{pal}' in slot {slot} "
                    f"but this map's obj_palettes programs '{effective}' there "
                    f"(declared winner wins; claimants: {winners}).")
            else:
                warnings.append(
                    f"Object '{obj.get('id')}' needs OBJ ramp '{pal}' in slot {slot} "
                    f"but this map programs '{effective}' there (declared winner wins; "
                    f"claimants: {winners}). Declare map.obj_palettes "
                    f"explicitly if the trade is intentional.")
    return errors, warnings


def validate_level(level_data, tilesets=None, all_level_ids=None):
    """Validate a loaded level dict. Returns (is_valid, list_of_errors, list_of_warnings, checks_passed)."""
    errors = []
    warnings = []
    passed = []

    if tilesets is None:
        tilesets = load_tilesets()

    # 1. Schema / Structure Check
    schema_ok = True
    required_top = ["id", "name", "map", "layers", "player"]
    for field in required_top:
        if field not in level_data:
            errors.append(f"Missing required field: '{field}'")
            schema_ok = False

    map_info = level_data.get("map", {})
    if not isinstance(map_info, dict):
        errors.append("'map' must be an object")
        schema_ok = False
    else:
        for f in ["width", "height", "tileset"]:
            if f not in map_info:
                errors.append(f"Missing map property: '{f}'")
                schema_ok = False

    if schema_ok:
        passed.append("Schema valid")

    level_id = level_data.get("id", "unknown")
    width = map_info.get("width", 0)
    height = map_info.get("height", 0)

    # Act tag (story zone, AGENTS.md 42.4/53.8): required, 1..255 (emitted
    # as a uint8 table byte).  An act-less level would silently join
    # zone 1's ActorId namespace and share its defeat bits.
    act = level_data.get("act")
    if isinstance(act, bool) or not isinstance(act, int) or act < 1 or act > 255:
        errors.append(f"Level '{level_id}' needs an integer 'act' 1..255 (story zone)")
    else:
        passed.append("Act tag valid")
    # Act-2 naming: act2_ ids live in act 2 and vice versa, so the
    # editor filter and the zone namespace never disagree.  Fixtures
    # keep their test_ prefix (test_act2_*), real levels use act2_*.
    # Generic cross-act levels (travel-mode arenas) use the arena_
    # prefix (test_arena_* for fixtures) and may live in any act.
    is_act2_name = level_id.startswith("act2_") or level_id.startswith("test_act2_")
    is_arena_name = level_id.startswith("arena_") or level_id.startswith("test_arena_")
    if isinstance(act, int) and not isinstance(act, bool):
        if not is_arena_name and is_act2_name != (act == 2):
            errors.append(f"Level '{level_id}': act2_ id prefix must match act 2 (got act {act})")

    # Bounds check
    if width <= 0 or width > MAX_WORLD_WIDTH:
        errors.append(f"Map width {width} is out of bounds (1..{MAX_WORLD_WIDTH})")
    if height <= 0 or height > MAX_WORLD_HEIGHT:
        errors.append(f"Map height {height} is out of bounds (1..{MAX_WORLD_HEIGHT})")

    # 2. Tileset & Tiles Check
    tileset_id = map_info.get("tileset", "")
    tileset = tilesets.get(tileset_id)
    tiles_ok = True

    if not tileset:
        errors.append(f"Unknown tileset: '{tileset_id}' (available: {list(tilesets.keys())})")
        tiles_ok = False
    else:
        tile_map = {t["id"]: t for t in tileset.get("tiles", [])}
        layers = level_data.get("layers", {})
        terrain = layers.get("terrain", [])

        # Check 2D grid or blocks
        if isinstance(terrain, list):
            if len(terrain) > 0 and isinstance(terrain[0], list):
                # 2D Grid
                if len(terrain) != height:
                    errors.append(f"Terrain grid row count ({len(terrain)}) does not match height ({height})")
                    tiles_ok = False
                for r_idx, row in enumerate(terrain):
                    if len(row) != width:
                        errors.append(f"Terrain grid row {r_idx} column count ({len(row)}) does not match width ({width})")
                        tiles_ok = False
                    for c_idx, cell in enumerate(row):
                        # cell can be "forest.tree" or "tree"
                        tile_name = cell.split(".")[-1] if "." in cell else cell
                        if tile_name not in tile_map:
                            errors.append(f"Unknown tile '{cell}' at ({c_idx}, {r_idx})")
                            tiles_ok = False
            elif len(terrain) > 0 and isinstance(terrain[0], dict):
                # Block list
                for b_idx, block in enumerate(terrain):
                    bx = block.get("x", 0)
                    by = block.get("y", 0)
                    bw = block.get("width", 0)
                    bh = block.get("height", 0)
                    bt = block.get("tile", "")
                    t_name = bt.split(".")[-1] if "." in bt else bt
                    if t_name not in tile_map:
                        errors.append(f"Unknown tile '{bt}' in terrain block {b_idx}")
                        tiles_ok = False
                    if bx < 0 or bx + bw > width or by < 0 or by + bh > height:
                        errors.append(f"Terrain block {b_idx} at ({bx},{by},{bw},{bh}) exceeds map bounds ({width}x{height})")
                        tiles_ok = False

    if tiles_ok and tileset:
        passed.append("Tiles valid")

    # 2b. Default ground check (single source of truth for unpainted cells)
    default_walkable = level_data.get("default_walkable", "")
    if not default_walkable:
        # Implicit rule: first tile with 'plain' in manifest order.
        for t in (tileset or {}).get("tiles", []):
            if "plain" in t.get("id", ""):
                default_walkable = "%s.%s" % (tileset_id, t["id"])
                break
    if not default_walkable:
        errors.append("No default_walkable field and no 'plain' tile in tileset '%s'" % tileset_id)
    else:
        short = default_walkable.split(".")[-1]
        tile_map = {t["id"]: t for t in (tileset or {}).get("tiles", [])}
        if short not in tile_map:
            errors.append("default_walkable tile '%s' is not in tileset '%s'" % (default_walkable, tileset_id))
        elif not tile_map[short].get("walkable", True):
            errors.append("default_walkable tile '%s' is not walkable" % default_walkable)
        else:
            passed.append("Default ground valid")

    # 3. Collision & Player Spawn Check (main spawn + named entries)
    FACING_WORDS = ("UP", "DOWN", "LEFT", "RIGHT",
                    "NORTH", "SOUTH", "WEST", "EAST")

    def check_point(px, py, facing_raw, label, tileset, width, height,
                    layers):
        """Validate one spawn-like point. Returns (ok, messages)."""
        ok = True
        msgs = []
        facing = str(facing_raw or "DOWN").upper()
        if facing not in FACING_WORDS:
            msgs.append((False, f"{label} facing '{facing_raw}' is unknown "
                                f"(want UP/DOWN/LEFT/RIGHT or a compass alias)"))
            ok = False
        if px < 0 or px >= width or py < 0 or py >= height:
            msgs.append((False, f"{label} ({px}, {py}) is outside map bounds "
                                f"({width}x{height})"))
            return False, msgs
        if px == 0 or px == width - 1 or py == 0 or py == height - 1:
            msgs.append((None, f"{label} ({px}, {py}) is on perimeter "
                               f"boundary wall"))
        if tileset:
            tile_map = {t["id"]: t for t in tileset.get("tiles", [])}
            terrain = layers.get("terrain", [])
            blocked = False
            if isinstance(terrain, list) and len(terrain) > 0 and isinstance(terrain[0], list):
                if py < len(terrain) and px < len(terrain[py]):
                    cell = terrain[py][px]
                    t_name = cell.split(".")[-1] if "." in cell else cell
                    if t_name in tile_map and not tile_map[t_name].get("walkable", True):
                        blocked = True
            elif isinstance(terrain, list) and len(terrain) > 0 and isinstance(terrain[0], dict):
                for block in terrain:
                    bx, by = block.get("x", 0), block.get("y", 0)
                    bw, bh = block.get("width", 0), block.get("height", 0)
                    bt = block.get("tile", "")
                    if bx <= px < bx + bw and by <= py < by + bh:
                        t_name = bt.split(".")[-1] if "." in bt else bt
                        if t_name in tile_map and not tile_map[t_name].get("walkable", True):
                            blocked = True
            if blocked:
                msgs.append((False, f"{label} at ({px}, {py}) is blocked by "
                                    f"non-walkable tile"))
                ok = False
        return ok, msgs

    collision_ok = True
    spawn_info = level_data.get("player", {}).get("spawn", {})
    # The spawn is compiled into SceneDefinition (game_new_game reads the
    # FIELD row), so the facing spelling must map to a Direction enum.
    _, msgs = check_point(spawn_info.get("x", -1), spawn_info.get("y", -1),
                          spawn_info.get("facing", "DOWN"), "Player spawn",
                          tileset, width, height,
                          level_data.get("layers", {}))
    for is_err, text in msgs:
        if is_err is False:
            errors.append(text)
            collision_ok = False
        elif is_err is None:
            warnings.append(text)
    # Named arrival entries (player.entry north/.../stairs_down): same
    # walkability contract as the main spawn; each is optional (unset
    # entries fall back to the main spawn at runtime).
    seen_entries = set()
    for key in ENTRY_KEYS:
        ent = get_entry(level_data, key)
        if ent is None:
            raw = ((level_data.get("player", {}) or {}).get("entry", {}) or {}).get(key)
            if raw is not None:
                errors.append(f"Player entry '{key}' has invalid coordinates "
                              f"({(raw or {}).get('x')},{(raw or {}).get('y')})")
                collision_ok = False
            continue
        seen_entries.add(key)
        _, msgs = check_point(ent.get("x", -1), ent.get("y", -1),
                              ent.get("facing", "DOWN"),
                              f"Player entry '{key}'", tileset, width, height,
                              level_data.get("layers", {}))
        for is_err, text in msgs:
            if is_err is False:
                errors.append(text)
                collision_ok = False
            elif is_err is None:
                warnings.append(text)

    if collision_ok:
        passed.append("Collision valid")
        passed.append("Player spawn valid")
        if seen_entries:
            passed.append("Player entries valid (%s)" % ", ".join(sorted(seen_entries)))

    # 3b. Default-ground walkability (§52.23): the ROM pre-fills every
    # interior cell with the level default, so a solid default bricks
    # movement, patrols and encounters map-wide while other tilesets
    # keep working.  Missing info stays silent (other checks own those
    # cases); only an explicitly solid default fails.
    default_tid = level_default_tile(level_data, tilesets)
    if default_tid and "." in default_tid:
        set_id, _, tile_id = default_tid.partition(".")
        ts = tilesets.get(set_id, {})
        tinfo = {t.get("id"): t for t in ts.get("tiles", [])}.get(tile_id)
        if tinfo is not None and not tinfo.get("walkable", True):
            errors.append(
                f"Default ground '{default_tid}' is not walkable: "
                f"unpainted interior cells would all be solid")

    # 4. Exits Check
    exits_ok = True
    exits = level_data.get("exits", [])
    for e_idx, exit_obj in enumerate(exits):
        ex = exit_obj.get("x", -1)
        ey = exit_obj.get("y", -1)
        target = exit_obj.get("target_scene", "")
        tx = exit_obj.get("target_x", -1)
        ty = exit_obj.get("target_y", -1)

        if ex < 0 or ex >= width or ey < 0 or ey >= height:
            errors.append(f"Exit {e_idx} gate position ({ex}, {ey}) is outside map bounds ({width}x{height})")
            exits_ok = False

        if target not in known_scene_names() and (all_level_ids is None or target not in all_level_ids):
            warnings.append(f"Exit {e_idx} target '{target}' is not in known scenes list")

        tunnel = exit_obj.get("tunnel", "")
        if tunnel and not tunnel_id_valid(tunnel):
            errors.append(
                f"Exit {e_idx} tunnel id '{tunnel}' is invalid (want "
                f"lowercase letters, digits and underscores, starting with "
                f"a letter, e.g. 'tunnel_town_field')")
            exits_ok = False

        # Named-destination exits: target_entry must name a known entry
        # key; the landing resolves to that destination entry (or its
        # main spawn) at compile time.  Combining tunnel + target_entry
        # is rejected by the tunnel pairing check (mouths must land on
        # the counterpart gate), not here.
        target_entry = (exit_obj.get("target_entry") or "").strip()
        if target_entry:
            if target_entry not in ENTRY_KEYS:
                errors.append(
                    f"Exit {e_idx} target_entry '{target_entry}' is unknown "
                    f"(want one of: {', '.join(ENTRY_KEYS)})")
                exits_ok = False

    if exits_ok:
        passed.append("Exits valid")

    # 4b. Edge neighbors (whole-edge links). Unknown targets are errors
    # (the compiler would abort on them); one-sided links only warn
    # (walk in works, walk back is a wall until the return is set).
    neighbors_ok = True
    neighbors = level_data.get("neighbors", {}) or {}
    if neighbors and not isinstance(neighbors, dict):
        errors.append("'neighbors' must be an object with north/south/east/west scene names")
        neighbors_ok = False
    else:
        for direction in ("north", "south", "east", "west"):
            target = (neighbors.get(direction) or "").strip() if isinstance(neighbors, dict) else ""
            if not target:
                continue
            if target not in known_scene_names() and (all_level_ids is None or target not in all_level_ids):
                errors.append(
                    f"Neighbor '{direction}' target '{target}' is not a known scene "
                    f"(point it at a registered scene)")
                neighbors_ok = False
    if neighbors_ok:
        passed.append("Neighbors valid")

    # Point-exit visibility + landing walkability are cross-file (the
    # landing cell lives in the target scene); see collision.py
    # point_exit_issues(), reported by main() and enforced by compile.py.

    # 5. Objects Check (full-fidelity actor slots: JSON must be able to
    # roundtrip the C WorldActorDefinition rows -- see decompile.py)
    objects_ok = True
    objects = level_data.get("objects", [])
    seen_obj_ids = set()
    for obj in objects:
        oid = obj.get("id")
        if not oid:
            errors.append("Object missing 'id'")
            objects_ok = False
        elif oid in seen_obj_ids:
            errors.append(f"Duplicate object ID: '{oid}'")
            objects_ok = False
        else:
            seen_obj_ids.add(oid)

        pos = obj.get("position", {})
        ox = pos.get("x", -1)
        oy = pos.get("y", -1)
        if ox < 0 or ox >= width or oy < 0 or oy >= height:
            errors.append(f"Object '{oid}' position ({ox}, {oy}) is outside map bounds")
            objects_ok = False

        otype = obj.get("type", "")
        props = obj.get("properties", {})
        if not isinstance(props, dict):
            errors.append(f"Object '{oid}' properties must be an object")
            objects_ok = False
            continue
        if not props.get("entity_id"):
            # Decorative objects (e.g. the south_field campfire) have no
            # engine actor row: decompile.py preserves them verbatim and
            # compile.py ignores them. Not an error, but they cannot
            # carry actor slots.
            warnings.append(f"Object '{oid}' has no entity_id: kept verbatim, ignored by compile")
            for key in ("actor_id", "hp", "max_hp", "battle", "ai"):
                if key in props:
                    errors.append(f"Object '{oid}' has no entity_id but carries actor slot '{key}'")
                    objects_ok = False
            continue
        # Entity ids must exist in the game layer (src/game/game_ids.h
        # defines; single source of truth, parsed so the list never
        # drifts).  Unknown ids would raise at C-compile time anyway —
        # surface them here with the fix instead.
        known_entities = known_entity_ids()
        ent_id = props.get("entity_id")
        if ent_id not in known_entities:
            errors.append(
                f"Object '{oid}': unknown entity_id '{ent_id}' — add "
                f"#define {ent_id} (ENTITY_ID_FIRST_GAME + N) to src/game/game_ids.h")
            objects_ok = False
        aid = props.get("actor_id", 0)
        if not isinstance(aid, int) or aid < 0 or aid > 128:
            errors.append(f"Object '{oid}' has invalid actor_id '{aid}' (0..128: zone bitmask bits)")
            objects_ok = False
        facing = props.get("facing", "DOWN")
        if facing not in ("UP", "DOWN", "LEFT", "RIGHT"):
            errors.append(f"Object '{oid}' has invalid facing '{facing}'")
            objects_ok = False
        for flag in props.get("flags", []):
            if flag not in ("HOSTILE", "BLOCKING", "INTERACTABLE"):
                errors.append(f"Object '{oid}' has unknown flag '{flag}'")
                objects_ok = False
        visual = props.get("visual", "?")
        if not isinstance(visual, str) or len(visual) != 1:
            errors.append(f"Object '{oid}' visual must be a single character")
            objects_ok = False
        if "sprite_kind" in props and props["sprite_kind"] not in ("ascii", "tile"):
            errors.append(f"Object '{oid}' sprite_kind must be 'ascii' or 'tile'")
            objects_ok = False
        if otype == "enemy":
            for key in ("hp", "max_hp", "ai"):
                if key not in props:
                    errors.append(f"Enemy object '{oid}' is missing properties.{key}")
                    objects_ok = False
            if "battle" not in props:
                errors.append(f"Enemy object '{oid}' is missing properties.battle")
                objects_ok = False
        for key in ("hp", "max_hp", "gold_reward"):
            if key in props and (not isinstance(props[key], int) or props[key] < 0):
                errors.append(f"Object '{oid}' has invalid {key} '{props[key]}'")
                objects_ok = False
        # Chest-sprite open state: open_flag/open_variable name the story
        # state that opens the chest (compile.py resolves them into the
        # banked chest_is_open_banked resolver).  Chests are OAM sprites
        # now, not floor paint: the retired open_tile prop is rejected
        # here so a stale level fails loudly instead of stamping water.
        # Names resolve at compile time (compile.py fails loudly on
        # unknown ones); here we only check the shape, so a typo
        # surfaces with the object id attached.
        if "open_tile" in props:
            errors.append(f"Object '{oid}' uses retired open_tile: chests "
                          f"are OAM sprites, open state comes from "
                          f"open_flag/open_variable only")
            objects_ok = False
        for key, prefix in (("open_flag", "STORY_FLAG_ID_"),
                            ("open_variable", "VARIABLE_ID_"),
                            ("spawn_flag", "STORY_FLAG_ID_"),
                            ("require_flag", "STORY_FLAG_ID_")):
                if key in props and (not isinstance(props[key], str) or
                                 not props[key].startswith(prefix)):
                    errors.append(f"Object '{oid}' {key} must name a {prefix}* id")
                    objects_ok = False
        # A non-hostile chest sprite with neither open prop silently
        # never opens (compile.py emits no resolver clause and the sprite
        # stays closed forever).  Require one, like open_tile used to
        # require a floor cell.  Hostile chest sprites (mimics: battle
        # prop) are exempt -- they open via defeat, never via flags.
        if (is_chest_sprite(obj) and "battle" not in props and
                not props.get("open_flag") and
                not props.get("open_variable")):
            errors.append(f"Object '{oid}' is a chest sprite with no "
                          f"open_flag/open_variable: it would never open")
            objects_ok = False

    # Lesson tiles (Carl): an AI_TUTOR hostile teaches through a
    # co-located dialogue static on the same tile (one visual sprite:
    # both render the same slime art).  The movement lesson branch
    # assumes this pairing -- a lone tutor would be stepped onto, and a
    # tutor without a lesson-giver never spars.  Fail loudly instead.
    for obj in objects:
        props = obj.get("properties", {}) or {}
        if obj.get("type") == "enemy" and props.get("ai") == "AI_TUTOR":
            pos = obj.get("position", {}) or {}
            mates = [o for o in objects
                     if o is not obj
                     and (o.get("position", {}) or {}).get("x") == pos.get("x")
                     and (o.get("position", {}) or {}).get("y") == pos.get("y")]
            lesson = [o for o in mates
                      if (o.get("properties", {}) or {}).get("dialogue")]
            if len(lesson) != 1:
                errors.append(
                    f"AI_TUTOR '{obj.get('id')}' needs exactly one co-located "
                    f"dialogue static on its tile (lesson before the spar), "
                    f"found {len(lesson)}")
                objects_ok = False

    # Engine actor-slot caps: actor_load_banked() spawns hostile rows into
    # World.actors (MAX_WORLD_ACTORS, parsed from src/world/world.h --
    # single source of truth) and friendly rows into g_static_actors
    # (MAX_STATIC_ACTORS, src/world/actor.h).  Rows beyond the cap are
    # SILENTLY DROPPED at runtime -- catch the overflow at validation
    # time instead.
    def _engine_cap(name, header):
        import re
        src = (Path(__file__).resolve().parent.parent.parent
               / "src" / "world" / header).read_text()
        m = re.search(r"#define %s\s+(\d+)" % name, src)
        return int(m.group(1)) if m else None

    hostile_cap = _engine_cap("MAX_WORLD_ACTORS", "world.h")
    static_cap = _engine_cap("MAX_STATIC_ACTORS", "actor.h")
    hostile_rows = [o.get("id") for o in objects
                    if (o.get("properties") or {}).get("entity_id")
                    and "HOSTILE" in effective_actor_flags(
                        o.get("type"), o.get("properties") or {})]
    static_rows = [o.get("id") for o in objects
                   if (o.get("properties") or {}).get("entity_id")
                   and "HOSTILE" not in effective_actor_flags(
                       o.get("type"), o.get("properties") or {})]
    if hostile_cap and len(hostile_rows) > hostile_cap:
        errors.append(
            f"Level has {len(hostile_rows)} hostile actors but the engine spawns at most "
            f"MAX_WORLD_ACTORS={hostile_cap}; extra would be silently dropped: {hostile_rows[hostile_cap:]}")
        objects_ok = False
    if static_cap and len(static_rows) > static_cap:
        errors.append(
            f"Level has {len(static_rows)} friendly actors but the engine loads at most "
            f"{static_cap} static rows (MAX_STATIC_ACTORS, src/world/actor.h); extra would be "
            f"silently dropped: {static_rows[static_cap:]}")
        objects_ok = False

    # Actor placement on walkable ground: the engine's move gate resolves
    # hostile/static actors only after the walkability check, so an actor
    # on solid art is inert (hostile) or unreachable (blocking).  Warn so
    # the mapper moves it instead of silently shipping an inert enemy.
    # Frozen TEST fixtures deliberately place a wall actor to lock the
    # behavior, so skip the warning for them.
    _is_test_level = str(level_data.get("id", "")).startswith("test_")
    if tileset and not _is_test_level:
        actor_grid = derive_collision(level_data, tileset)
        for obj in objects:
            props = obj.get("properties") or {}
            if not props.get("entity_id"):
                continue  # decoration object: no engine actor row
            flags = effective_actor_flags(obj.get("type"), props)
            kind = "hostile" if "HOSTILE" in flags else (
                "blocking" if "BLOCKING" in flags else None)
            if not kind:
                continue
            px = (obj.get("position") or {}).get("x", -1)
            py = (obj.get("position") or {}).get("y", -1)
            if (0 <= px < width and 0 <= py < height and not actor_grid[py][px]):
                warnings.append(
                    f"Object '{obj.get('id')}' ({kind}) at ({px},{py}) is on "
                    f"non-walkable art: the engine cannot engage or stand on it "
                    f"(move it to walkable ground).")

    if objects_ok:
        passed.append("Objects valid")

    # 5b. Per-map OBJ palette overrides (map.obj_palettes): sparse
    # slot -> artist ramp. Unknown ramps or out-of-range slots fail the
    # build (typos must never ship silent wrong colors); same-slot
    # conflicts only warn (declared winner wins, losers reported).
    opal_errors, opal_warnings = validate_obj_palettes(level_data)
    errors.extend(opal_errors)
    warnings.extend(opal_warnings)
    if not opal_errors:
        passed.append("OBJ palettes valid")

    is_valid = (len(errors) == 0)
    return is_valid, errors, warnings, passed


def neighbor_check_cli():
    """`validate.py --neighbor-check [override.json]`: JSON edge-pairing
    report for the editor. Reads all real levels from disk; an optional
    JSON document ({from_id, data}) from the override file (or stdin)
    replaces one level (unsaved editor state). Prints {success, links}
    for the overridden level, else {success, errors, warnings}."""
    tilesets = load_tilesets()
    repo_root = Path(__file__).resolve().parent.parent.parent
    levels_dir = repo_root / "levels"
    levels_by_id = {}
    for p in sorted(levels_dir.glob("*.json")):
        if not is_level_file(p):
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("id"):
            levels_by_id[data["id"]] = data
    override = None
    if len(sys.argv) >= 3 and sys.argv[2]:
        try:
            override = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            override = None
    if override is None:
        try:
            if not sys.stdin.isatty():
                raw = sys.stdin.read().strip()
                if raw:
                    override = json.loads(raw)
        except (OSError, ValueError):
            override = None
    from_id = None
    if isinstance(override, dict):
        fid = override.get("from_id")
        data = override.get("data")
        if isinstance(fid, str) and isinstance(data, dict):
            from_id = fid
            levels_by_id[fid] = data
    try:
        if from_id and from_id in levels_by_id:
            links = edge_link_report(from_id, levels_by_id[from_id],
                                     levels_by_id, tilesets)
            print(json.dumps({"success": True, "links": links}))
        else:
            errors, warnings = neighbor_pairing_issues(levels_by_id, tilesets)
            geo_errors, geo_warnings = edge_geometry_issues(levels_by_id,
                                                            tilesets)
            print(json.dumps({"success": True,
                              "errors": errors + geo_errors,
                              "warnings": warnings + geo_warnings}))
    except SystemExit as exc:
        print(json.dumps({"success": False, "error": str(exc)}))


def validate_spawn_refs():
    """EVENT_ACTION_SPAWN_SLIME_TRIO rows must carry the current slime
    ow_type byte (arg0).  The byte is positional (sorted enemy-type
    order), so adding an enemy type can renumber it; a stale byte
    renders the wrong overworld sprite with no compile error.  The
    single source is compile.resolve_enemy_ow (same function the level
    compiler uses for actor rows) — this fails loudly on drift instead
    of hand-syncing.  Errors only."""
    import re
    errors = []
    repo_root = Path(__file__).resolve().parent.parent.parent
    tools_dir = Path(__file__).resolve().parent.parent
    if str(tools_dir / "screen_compiler") not in sys.path:
        sys.path.insert(0, str(tools_dir / "screen_compiler"))
    try:
        from compile import load_enemy_types, resolve_enemy_ow
        want = resolve_enemy_ow(
            {"properties": {"enemy_type": "slime"}}, load_enemy_types())
    except (SystemExit, ValueError, ImportError) as exc:
        return [f"Cannot resolve slime ow_type: {exc}"]
    if want is None:
        return ["slime enemy type has no overworld art: spawn would be spriteless"]
    events_c = repo_root / "src" / "game" / "events_content.c"
    try:
        text = events_c.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"Cannot read {events_c}: {exc}"]
    found = False
    for m in re.finditer(
            r"EVENT_ACTION_SPAWN_SLIME_TRIO\s*,\s*(\d+)\s*,\s*0\s*,\s*0", text):
        found = True
        if int(m.group(1)) != want:
            errors.append(
                f"events_content.c SPAWN_SLIME_TRIO ow byte is {m.group(1)} "
                f"but slime resolves to {want} — update the row (never the "
                f"resolver)")
    if not found:
        errors.append("No EVENT_ACTION_SPAWN_SLIME_TRIO row in events_content.c")
    # Bank agreement: the spawn body, the event table, and the trampoline
    # dispatch must all live on GAME_EVENT_BANK, else the body's in-bank
    # row scan becomes a cross-bank wild read (2026-11-03 spawn failure).
    try:
        game_ids_h = (repo_root / "src" / "game" / "game_ids.h").read_text(
            encoding="utf-8")
        event_c = (repo_root / "src" / "core" / "event.c").read_text(
            encoding="utf-8")
        spawn_c = (repo_root / "src" / "game"
                   / "slime_trio_spawn_banked.c").read_text(encoding="utf-8")
    except OSError as exc:
        return errors + [f"Cannot read bank-agreement sources: {exc}"]
    want_banks = [int(m.group(1)) for m in re.finditer(
        r"#define\s+GAME_EVENT_BANK\s+(\d+)", game_ids_h)]
    if not want_banks:
        errors.append("game_ids.h: GAME_EVENT_BANK not found")
        return errors
    for label, src, pat in (
            ("events_content.c",
             text, r"^#pragma\s+bank\s+(\d+)"),
            ("slime_trio_spawn_banked.c",
             spawn_c, r"^#pragma\s+bank\s+(\d+)")):
        # Anchored to start-of-line (re.M): events_content.c mentions
        # "#pragma bank 10" inside its own block comment (line 6), which
        # an unanchored search would match instead of the directive.
        got_banks = [int(m.group(1)) for m in re.finditer(pat, src, re.M)]
        if not got_banks:
            errors.append(f"{label}: no #pragma bank found")
        elif got_banks != want_banks:
            errors.append(
                f"{label}: #pragma bank {got_banks} "
                f"but GAME_EVENT_BANK is {want_banks}")
    if re.search(
            r"g_bk_call_bank\s*=\s*g_event_bank\s*;\s*\n\s*"
            r"g_bk_call_target\s*=\s*\(uint16_t\)"
            r"&game_slime_trio_spawn_banked",
            event_c):
        return errors
    m_block = re.search(
        r"((?:(?:#(?:ifdef|ifndef|if|else|endif)[^\n]*|"
        r"g_bk_call_bank\s*=\s*\d+\s*;)\s*\n\s*)+)"
        r"g_bk_call_target\s*=\s*\(uint16_t\)"
        r"&game_slime_trio_spawn_banked",
        event_c)
    if not m_block:
        errors.append(
            "event.c: slime-trio g_bk_call_bank dispatch not found")
    else:
        dispatch_banks = [int(m.group(1)) for m in re.finditer(
            r"g_bk_call_bank\s*=\s*(\d+)\s*;", m_block.group(1))]
        if not dispatch_banks:
            errors.append(
                "event.c: slime-trio g_bk_call_bank dispatch not found")
        elif dispatch_banks != want_banks:
            errors.append(
                f"event.c: g_bk_call_bank {dispatch_banks} "
                f"but GAME_EVENT_BANK is {want_banks}")
    return errors


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--neighbor-check":
        neighbor_check_cli()
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "--dialogue-refs":
        errors, warnings = validate_dialogue_refs()
        for w in warnings:
            print(f"WARNING: {w}")
        for e in errors:
            print(f"ERROR: {e}")
        if errors:
            sys.exit(1)
        print(f"dialogue refs OK ({len(warnings)} warning(s))")
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "--shop-refs":
        errors = validate_shop_refs()
        for e in errors:
            print(f"ERROR: {e}")
        if errors:
            sys.exit(1)
        print("shop refs OK")
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "--spawn-refs":
        errors = validate_spawn_refs()
        for e in errors:
            print(f"ERROR: {e}")
        if errors:
            sys.exit(1)
        print("spawn refs OK")
        return
    if len(sys.argv) < 2:
        print("Usage: validate.py <level1.json> [level2.json ...]")
        print("       validate.py --dialogue-refs")
        print("       validate.py --shop-refs")
        print("       validate.py --spawn-refs")
        sys.exit(1)

    tilesets = load_tilesets()
    file_paths = []
    for arg in sys.argv[1:]:
        matches = glob.glob(arg)
        if matches:
            file_paths.extend(matches)
        else:
            file_paths.append(arg)

    # The scene id registry is tooling state, not a level — never validate
    # it as one (the shell glob levels/*.json matches it).
    file_paths = [p for p in file_paths
                  if os.path.basename(p) != "registry.json"]

    # Collect all level IDs first
    all_level_ids = set()
    loaded_levels = []
    for p in file_paths:
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
                loaded_levels.append((p, data))
                if "id" in data:
                    all_level_ids.add(data["id"])
        except Exception as e:
            print(f"Error loading {p}: {e}")
            sys.exit(1)

    overall_success = True

    # Registry agreement (runs with real levels in the set — fixture
    # runs validate the frozen TEST set, which intentionally has no
    # registry entries): every level file needs a registry id and every
    # live registry entry needs its file.  This is the loud failure for
    # unregistered levels (fix: save the level in the editor).
    if any(not sid.startswith("test_") for sid in all_level_ids):
        for warn in registry_warnings():
            print(f"WARNING: {warn}")
        for err in validate_registry_consistency():
            print(f"ERROR: {err}")
            overall_success = False

    # Cross-file check: nonzero actor_id values drive the zone defeat
    # bitmask (bit N-1 per ActorId N) and must be unique within a zone
    # (levels/*.json act): leaving a zone clears its bits, so a later
    # zone may reuse ids.  Cross-zone duplicates are fine.
    seen_actor_ids = {}
    for p, data in loaded_levels:
        zone = data.get("act", 1)
        for obj in data.get("objects", []):
            props = obj.get("properties", {}) or {}
            aid = props.get("actor_id", 0)
            if isinstance(aid, int) and aid != 0:
                if (zone, aid) in seen_actor_ids:
                    print(f"ERROR: actor_id {aid} used by both "
                          f"'{seen_actor_ids[(zone, aid)]}' and '{obj.get('id')}' in act {zone} (must be unique within a zone)")
                    overall_success = False
                else:
                    seen_actor_ids[(zone, aid)] = obj.get("id")

    # Cross-file check: neighbor links must be reciprocal (walk back).
    # One-sided links used to warn; they now fail loudly -- a missing
    # return silently strands the walk-back route (castle_entry's
    # inverted east/west pair teleported players across the map), so a
    # deliberate one-way link must go through a point exit instead.
    _OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}
    _by_id = {}
    for _, data in loaded_levels:
        if isinstance(data, dict) and data.get("id"):
            _by_id[data["id"]] = data
    for p, data in loaded_levels:
        if not isinstance(data, dict):
            continue
        for direction in ("north", "south", "east", "west"):
            target = ((data.get("neighbors", {}) or {}).get(direction) or "").strip()
            if not target or target not in _by_id:
                continue
            back = ((_by_id[target].get("neighbors", {}) or {}).get(_OPPOSITE[direction]) or "").strip()
            if back != data.get("id"):
                # A point-exit trigger back counts as a return path (e.g. a
                # door into a map whose whole edge belongs elsewhere).
                returns = [e for e in (_by_id[target].get("exits", []) or [])
                           if e.get("target_scene") == data.get("id")]
                if returns:
                    continue
                print(f"ERROR: {os.path.basename(p)} edge '{direction}' -> '{target}' "
                      f"has no return link ({target} {_OPPOSITE[direction]} is '{back or 'unset'}')")
                overall_success = False

    # Cross-file gate: whole-edge links must pair up geometrically so the
    # player can never land inside a wall or get trapped (collision.py is
    # the one implementation; compile.py aborts on the same errors).
    if any(not sid.startswith("test_") for sid in all_level_ids):
        _pair_errors, _pair_warnings = neighbor_pairing_issues(_by_id, tilesets)
        for warn in _pair_warnings + unused_entry_warnings(_by_id):
            print(f"WARNING: {warn}")
        for err in _pair_errors:
            print(f"ERROR: {err}")
            overall_success = False
        _geo_errors, _geo_warnings = edge_geometry_issues(_by_id, tilesets)
        for warn in _geo_warnings:
            print(f"WARNING: {warn}")
        for err in _geo_errors:
            print(f"ERROR: {err}")
            overall_success = False
        # Tunnels: linked exit pairs must have exactly two mutual mouths
        # with spawn-tracks-gate landings (same gate as compile.py).
        _tun_errors, _tun_warnings = tunnel_issues(_by_id)
        for warn in _tun_warnings:
            print(f"WARNING: {warn}")
        for err in _tun_errors:
            print(f"ERROR: {err}")
            overall_success = False
        # Point exits: landing cell must be walkable (stuck spawn) and the
        # gate art must read as a portal (invisible triggers).
        _px_errors, _px_warnings = point_exit_issues(_by_id, tilesets)
        for warn in _px_warnings:
            print(f"WARNING: {warn}")
        for err in _px_errors:
            print(f"ERROR: {err}")
            overall_success = False

    for p, data in loaded_levels:
        basename = os.path.basename(p)
        print(f"\n{basename}\n")
        valid, errors, warnings, passed = validate_level(data, tilesets, all_level_ids)

        for p_item in passed:
            print(f"✓ {p_item}")

        for w_item in warnings:
            print(f"WARNING: {w_item}")

        if errors:
            overall_success = False
            for e_item in errors:
                print(f"ERROR: {e_item}")
            print("\nLEVEL INVALID")
        else:
            print("\nLEVEL VALID")

    sys.exit(0 if overall_success else 1)


if __name__ == "__main__":
    main()
