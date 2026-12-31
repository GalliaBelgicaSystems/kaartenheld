#!/usr/bin/env python3
"""
journey_compile.py - Travel content JSON to C for the travel-demo ROM.

journeys/routes/*.json + journeys/events/*.json
    -> src/game/travel_content.c
       (g_travel_routes[] + g_travel_events[] + counts, ROM bank 14)

The travel-demo ROM links this; the main ROMs exclude it via the
TRAVEL_SRCS Makefile filter, so journey content can never affect the
main game or its memory budget.

Route schema:
    id, name (<=20 chars), start (scene in levels/registry.json),
    destination (scene), dest_x/dest_y (inside the level bounds),
    act (1..9: the act this road belongs to),
    supply (provisions_price + provisions_per_day burn),
    camp (hunt provisions min..max + delay_min..max + jackpot
    min..max at jackpot_chance %, rest heal + delay, starve
    provisions hp + every, study save/lost min..max + provisions),
    weather (optional per-weather weight 0..255 + stay/decay
    0..5 fifths (chance the condition holds tomorrow, minus decay
    per consecutive day held) + extra provisions -10..10 per day +
    hunt jackpot-chance delta -100..+100; each road tunes its own
    climate, so a desert road drinks more and a northern act snows),
    weather_max_shifts (optional, default 1: at most that many
    weather changes per trip; 0 locks the first roll, 255 unlimited),
    methods (1..2 entries: paid instant or foot slog with its own
    event pool; every pool event must list the road act in its
    own acts tag, and so must every opt battle it stages).

Event schemas (kind):
    battle: text (<=20), battle (BATTLE_* in src/world/actor.h).
    choice: text (<=20 prompt), opt1/opt2 (<=8 option labels),
            opt1_effects/opt2_effects objects: text (<=20 result),
            risk (ALWAYS 50: every scenario shares the same
            success/failure odds), optional battle (battle event id:
            that option fights), or numeric effects (gold
            -30000..30000, provisions -30..30, heal/hurt 0..30,
            delay/save/days 0..10), plus a fail object with text
            (<=20 fail line), optional fail battle, and fail_*
            numeric overrides (absent key = 0).  Optional wx object
            per option maps a weather name to hurt/delay/save/days/
            provisions deltas (-10..10) applied when that weather is
            active (e.g. rain makes a ford hurt more, fog eats a
            shortcut's save); battle options only support hurt.
            Optional acts (default: every act 1..9).
            Optional only_in (default: any weather): the event
            only stages while one of the listed weathers holds
            (e.g. a fog event needs fog).  Pools must keep at least
            one admissible event for every weather the road allows,
            or compilation fails.
    ruins: text (<=20, prompt), explore_text (<=20, enter line),
            ignore_text (<=20).

Usage:
    python3 tools/screen_compiler/journey_compile.py --all -o src/game/travel_content.c
    python3 tools/screen_compiler/journey_compile.py --all --check
"""
import argparse
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent

ROUTES_DIR = REPO_ROOT / "journeys" / "routes"
EVENTS_DIR = REPO_ROOT / "journeys" / "events"
REGISTRY = REPO_ROOT / "levels" / "registry.json"
ACTOR_H = REPO_ROOT / "src" / "world" / "actor.h"
LEVELS_DIR = REPO_ROOT / "levels"

# Shared level collision (walkability for raid-spawn checks) and the
# tileset store: same modules the level validator and the walkthrough
# planner use (single source of truth, never a reimplementation).
sys.path.insert(0, str(REPO_ROOT / "tools" / "level_compiler"))
from validate import load_tilesets  # noqa: E402
from collision import derive_collision  # noqa: E402

OUT_DEFAULT = REPO_ROOT / "src" / "game" / "travel_content.c"
OUT_IDS_NAME = "travel_routes_generated.h"
OUT_LAYOUT_NAME = "travel_layout.json"

TRAVEL_POOL_MAX = 64
TRAVEL_SURPRISE_MAX = 32
TRAVEL_TEXT_LEN = 20
TRAVEL_NAME_LEN = 11
TRAVEL_OPT_LEN = 8
TRAVEL_DEST_LEN = 8
TRAVEL_METHODS_MAX = 2
TRAVEL_DANGER_MAX = 4
TRAVEL_DOT_MAX = 16
TRAVEL_MARKER_FLOOR = 3
TRAVEL_BANK = 14
TRAVEL_WEATHER_COUNT = 8

_TRAVEL_METHOD_SIZE = (
    (TRAVEL_NAME_LEN + 1) + 2 + 1 + 1 + 1
    + TRAVEL_POOL_MAX + TRAVEL_POOL_MAX
    + 1 + TRAVEL_SURPRISE_MAX + TRAVEL_SURPRISE_MAX
    + 1
)
_TRAVEL_OUTCOME_SIZE = 30
_TRAVEL_WXMOD_SIZE = 8


def _pack_layout():
    specs = [
        ("TravelRoute", [
            ("name", TRAVEL_TEXT_LEN + 1),
            ("dest_scene", 1),
            ("act", 1),
            ("dest_x", 1),
            ("dest_y", 1),
            ("raid_scene", 1),
            ("raid_x", 1),
            ("raid_y", 1),
            ("raid_music", 1),
            ("raid_max_left", 1),
            ("provisions_price", 1),
            ("provisions_per_day", 1),
            ("hunt_prov_min", 1),
            ("hunt_prov_max", 1),
            ("hunt_jackpot_min", 1),
            ("hunt_jackpot_max", 1),
            ("hunt_jackpot_chance", 1),
            ("starve_prov_hp", 1),
            ("starve_prov_every", 1),
            ("hunt_delay_min", 1),
            ("hunt_delay_max", 1),
            ("rest_heal", 1),
            ("rest_delay", 1),
            ("study_save_min", 1),
            ("study_save_max", 1),
            ("study_lost_min", 1),
            ("study_lost_max", 1),
            ("study_prov", 1),
            ("weather_weight", TRAVEL_WEATHER_COUNT),
            ("weather_stay", TRAVEL_WEATHER_COUNT),
            ("weather_decay", TRAVEL_WEATHER_COUNT),
            ("weather_prov", TRAVEL_WEATHER_COUNT),
            ("weather_hunt", TRAVEL_WEATHER_COUNT),
            ("weather_max_shifts", 1),
            ("method_count", 1),
            ("gear_tier", 1),
            ("methods", TRAVEL_METHODS_MAX * _TRAVEL_METHOD_SIZE),
            ("camp_merchants", 2),
            ("est_days", 1),
            ("marker_min", 1),
            ("marker_max", 1),
            ("dest_name", TRAVEL_DEST_LEN + 1),
        ]),
        ("TravelMethod", [
            ("name", TRAVEL_NAME_LEN + 1),
            ("cost_gold", 2),
            ("steps", 1),
            ("frequency", 1),
            ("pool_count", 1),
            ("pool_event", TRAVEL_POOL_MAX),
            ("pool_weight", TRAVEL_POOL_MAX),
            ("surprise_count", 1),
            ("surprise_event", TRAVEL_SURPRISE_MAX),
            ("surprise_weight", TRAVEL_SURPRISE_MAX),
            ("danger", 1),
        ]),
        ("TravelEvent", [
            ("kind", 1),
            ("battle", 1),
            ("enemy_name", TRAVEL_NAME_LEN + 1),
            ("enemy_hp", 1),
            ("victory_gold", 2),
            ("victory_days", 1),
            ("victory_provisions", 1),
            ("late_hp", 1),
            ("text", TRAVEL_TEXT_LEN + 1),
            ("weather_mask", 1),
            ("opt_label", 2 * (TRAVEL_OPT_LEN + 1)),
            ("opt_risk", 2),
            ("opt_ok", 2 * _TRAVEL_OUTCOME_SIZE),
        ]),
    ]
    fields = []
    sizes = []
    for sname, entries in specs:
        off = 0
        for fname, sz in entries:
            fields.append((sname, fname, off))
            off += sz
        sizes.append((sname, off))
    sizes.extend([
        ("TravelOutcome", _TRAVEL_OUTCOME_SIZE),
        ("TravelWxMod", _TRAVEL_WXMOD_SIZE),
    ])
    return fields, sizes


# Canonical struct layout mirror (must match src/game/travel.h byte
# for byte: SDCC packs these tables with no padding, verified against
# the linked ROM).  Single source of truth for travel_content.c
# offsetof/sizeof pins and travel_layout.json.
LAYOUT_FIELDS, LAYOUT_SIZES = _pack_layout()

# Fixed weather vocabulary (ids match travel.h TRAVEL_WEATHER_*).
WEATHER_NAMES = ["clear", "rain", "storm", "heat",
                 "cold", "wind", "snow", "fog"]
WEATHER_ID = {n: i for i, n in enumerate(WEATHER_NAMES)}

# Journey scenery biomes.  Each route declares origin_biome/destination_biome
# from this set; the travel art pipeline fetches assets/travels/<biome>.png
# for each side (see assets/travel-screen.tiles.json "scenery").
TRAVEL_BIOMES = {"forest", "village", "desolate", "snow", "swamp"}

WX_MOD_KEYS = ("hurt", "delay", "save", "days", "provisions")


def fail(msg):
    raise ValueError(msg)


def c_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def load_battle_ids():
    text = ACTOR_H.read_text(encoding="utf-8")
    ids = {}
    for m in re.finditer(r"\b(BATTLE_[A-Z0-9_]+)\s*=\s*(\d+)", text):
        ids[m.group(1)] = int(m.group(2))
    if "BATTLE_SLIME" not in ids:
        fail("actor.h: BATTLE_* ids not found (header shape changed?)")
    return ids


def load_registry():
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    return reg.get("scenes", {})


def load_level_size(scene_id):
    for path in LEVELS_DIR.glob("*.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if doc.get("id") == scene_id:
            m = doc.get("map", {})
            return (int(m["width"]), int(m["height"]))
    fail("level JSON for scene '%s' not found" % scene_id)


def check_text(field, value, owner):
    if not isinstance(value, str):
        fail("%s: field '%s' must be a string" % (owner, field))
    if len(value) > TRAVEL_TEXT_LEN:
        fail("%s: field '%s' is %d chars (max %d): %r"
             % (owner, field, len(value), TRAVEL_TEXT_LEN, value))
    if not re.fullmatch(r"[A-Z0-9 .!'+?,:\-/]*", value):
        fail("%s: field '%s' has non-staging chars (A-Z0-9 .!'+?,:-/): %r"
             % (owner, field, value))


def check_weather_list(doc, eid):
    """Event weather whitelist (`only_in`): which weathers this event
    may stage in.  Absent means every weather; otherwise a non-empty
    list of weather names.  Returns an 8-bit admissibility mask
    (bit w set = stages while weather w holds)."""
    wx = doc.get("only_in", None)
    if wx is None:
        return 0xFF
    if not isinstance(wx, list) or not wx:
        fail("%s: only_in must be a non-empty list of weather names"
             % eid)
    mask = 0
    for w in wx:
        if w not in WEATHER_ID:
            fail("%s: only_in unknown weather '%s'" % (eid, w))
        mask |= (1 << WEATHER_ID[w])
    return mask


def check_acts(doc, eid):
    """Acts tag: which acts an event may appear on. Absent means every
    act (all-acts default keeps old files valid); otherwise a non-empty
    list of 1..9. Routes admit only pool events listing their act."""
    acts = doc.get("acts", None)
    if acts is None:
        return list(range(1, 10))
    if not isinstance(acts, list) or not acts:
        fail("%s: acts must be a non-empty list of 1..9" % eid)
    for a in acts:
        if not isinstance(a, int) or not (1 <= a <= 9):
            fail("%s: acts entries must be 1..9" % eid)
    return sorted(set(acts))


OUTCOME_BOUNDS = (
    ("gold", -30000, 30000),
    ("provisions", -30, 30),
    ("heal", 0, 30),
    ("hurt", 0, 30),
    ("delay", 0, 10),
    ("save", 0, 10),
    ("days", 0, 10),
)


def validate_outcome(doc, owner_prefix, eid):
    """Validate one outcome branch (success or fail) of a choice option."""
    battle_ref = doc.get("battle", None)
    if battle_ref is not None:
        # A fight may only combine with ambush hurt (struck on the way in);
        # everything else belongs to the non-fight path.
        for key in ("gold", "provisions", "heal", "delay", "save", "days"):
            if key in doc:
                fail("%s: %s mixes battle with '%s'" % (eid, owner_prefix, key))
        v = doc.get("hurt", 0)
        if not isinstance(v, int) or not (0 <= v <= 30):
            fail("%s: %s.hurt must be 0..30" % (eid, owner_prefix))
    else:
        for key, lo, hi in OUTCOME_BOUNDS:
            v = doc.get(key, 0)
            if not isinstance(v, int) or not (lo <= v <= hi):
                fail("%s: %s.%s must be %d..%d"
                     % (eid, owner_prefix, key, lo, hi))
    return battle_ref


def load_events(battle_ids):
    events = []
    seen = set()
    for path in sorted(EVENTS_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        eid = doc.get("id")
        if not eid or eid in seen:
            fail("event %s: missing or duplicate id" % path.name)
        seen.add(eid)
        kind = doc.get("kind")
        if kind == "battle":
            check_text("text", doc.get("text"), eid)
            b = doc.get("battle")
            if b not in battle_ids:
                fail("%s: unknown battle '%s'" % (eid, b))
            check_text("enemy_name", doc.get("enemy_name"), eid)
            if len(doc["enemy_name"]) > 11:
                fail("%s: enemy_name is %d chars (banner cap 11): %r"
                     % (eid, len(doc["enemy_name"]), doc["enemy_name"]))
            hp = doc.get("enemy_hp")
            if not isinstance(hp, int) or not (1 <= hp <= 255):
                fail("%s: enemy_hp must be 1..255" % eid)
            gold = doc.get("victory_gold")
            if not isinstance(gold, int) or not (0 <= gold <= 30000):
                fail("%s: victory_gold must be 0..30000" % eid)
            days = doc.get("victory_days")
            if not isinstance(days, int) or not (0 <= days <= 255):
                fail("%s: victory_days must be 0..255" % eid)
            vprov = doc.get("victory_provisions", 0)
            if not isinstance(vprov, int) or not (0 <= vprov <= 30):
                fail("%s: victory_provisions must be 0..30" % eid)
            late = doc.get("late_enemy_hp")
            if not isinstance(late, int) or not (1 <= late <= 255):
                fail("%s: late_enemy_hp must be 1..255" % eid)
            events.append({"id": eid, "kind": "battle", "battle": b,
                           "text": doc["text"], "enemy_name": doc["enemy_name"],
                           "enemy_hp": hp, "victory_gold": gold,
                           "victory_days": days, "late_hp": late,
                           "victory_provisions": vprov,
                           "acts": check_acts(doc, eid),
                           "weather_mask": check_weather_list(doc, eid)})
        elif kind == "choice":
            check_text("text", doc.get("text"), eid)
            for opt in ("opt1", "opt2"):
                label = doc.get(opt)
                if not isinstance(label, str) or not (1 <= len(label) <= TRAVEL_OPT_LEN):
                    fail("%s: %s must be 1..%d chars" % (eid, opt, TRAVEL_OPT_LEN))
                check_text(opt, label, eid)
                opt_doc = doc.get(opt + "_effects")
                if opt_doc is None:
                    opt_doc = {}
                if not isinstance(opt_doc, dict):
                    fail("%s: %s_effects must be an object" % (eid, opt))
                check_text(opt + "_text", opt_doc.get("text"), eid)
                risk = opt_doc.get("risk")
                if risk != 50:
                    fail("%s: %s_effects.risk must be 50 (every scenario "
                         "shares the same success/failure odds)" % (eid, opt))
                battle_ref = validate_outcome(opt_doc, opt + "_effects", eid)
                wx = opt_doc.get("wx", None)
                if wx is not None:
                    if not isinstance(wx, dict) or not wx:
                        fail("%s: %s_effects.wx must be a non-empty "
                             "object keyed by weather name" % (eid, opt))
                    for k, mod in wx.items():
                        if k not in WEATHER_ID:
                            fail("%s: %s_effects.wx unknown weather '%s'"
                                 % (eid, opt, k))
                        if not isinstance(mod, dict) or not mod:
                            fail("%s: %s_effects.wx.%s must be a "
                                 "non-empty object" % (eid, opt, k))
                        for dk, dv in mod.items():
                            if battle_ref is not None and dk != "hurt":
                                fail("%s: %s_effects.wx.%s only supports "
                                     "'hurt' with a battle (got '%s')"
                                     % (eid, opt, k, dk))
                            if dk not in WX_MOD_KEYS:
                                fail("%s: %s_effects.wx.%s unknown delta "
                                     "'%s'" % (eid, opt, k, dk))
                            if not isinstance(dv, int) or \
                                    not (-10 <= dv <= 10):
                                fail("%s: %s_effects.wx.%s.%s must be "
                                     "-10..10" % (eid, opt, k, dk))
                fail_doc = opt_doc.get("fail", None)
                if not isinstance(fail_doc, dict):
                    fail("%s: %s_effects.fail must be an object with "
                         "text + effects" % (eid, opt))
                check_text(opt + "_fail_text", fail_doc.get("text"), eid)
                validate_outcome(fail_doc, opt + "_effects.fail", eid)
            events.append({"id": eid, "kind": "choice",
                           "text": doc["text"], "doc": doc,
                           "acts": check_acts(doc, eid),
                           "weather_mask": check_weather_list(doc, eid)})
        elif kind == "ruins":
            check_text("text", doc.get("text"), eid)
            check_text("explore_text", doc.get("explore_text"), eid)
            check_text("ignore_text", doc.get("ignore_text"), eid)
            events.append({"id": eid, "kind": "ruins",
                           "text": doc["text"],
                           "help_text": doc["explore_text"],
                           "ignore_text": doc["ignore_text"],
                           "gold": 0, "delay": 0, "ignore": 0,
                           "acts": check_acts(doc, eid),
                           "weather_mask": check_weather_list(doc, eid)})
        else:
            fail("%s: kind must be 'battle', 'choice' or 'ruins'" % eid)
    if not events:
        fail("no events in journeys/events/")
    if len(events) >= 255:
        fail("too many events (%d, max 254: 255 is TRAVEL_EVENT_NONE)"
             % len(events))
    return events


def load_routes(scenes, event_ids, event_acts, event_masks, event_kinds):
    routes = []
    seen = set()
    # Raid-arena level docs, parsed once per compile (not once per route).
    _arena_docs = {}
    _tilesets = load_tilesets()
    for path in sorted(ROUTES_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        rid = doc.get("id")
        if not rid or rid in seen:
            fail("route %s: missing or duplicate id" % path.name)
        seen.add(rid)
        check_text("name", doc.get("name"), rid)
        for key in ("start", "destination"):
            if doc.get(key) not in scenes:
                fail("%s: unknown scene '%s' (%s not in registry.json)"
                     % (rid, doc.get(key), key))
        for key in ("origin_biome", "destination_biome"):
            if doc.get(key) not in TRAVEL_BIOMES:
                fail("%s: %s must be one of %s (assets/travels/<biome>.png)"
                     % (rid, key, sorted(TRAVEL_BIOMES)))
        w, h = load_level_size(doc["destination"])
        for key in ("dest_x", "dest_y"):
            if not isinstance(doc.get(key), int):
                fail("%s: %s must be an integer" % (rid, key))
        if not (0 <= doc["dest_x"] < w and 0 <= doc["dest_y"] < h):
            fail("%s: dest (%d,%d) outside %dx%d level"
                 % (rid, doc["dest_x"], doc["dest_y"], w, h))
        # Morning RAID detour (same-biome arena): which arena zone the
        # raid loads, plus its spawn.  Exits need no level data: any
        # border cell of a live raid detour suspends the journey (the
        # banked gate in scene_load.c), gated on the kill quota below.
        # The spawn must be free and walkable, and the arena tileset
        # must match the route's origin biome (raid never changes biome).
        raid = doc.get("raid")
        if not isinstance(raid, dict):
            fail("%s: raid must be an object with scene/x/y" % rid)
        if raid.get("scene") not in scenes:
            fail("%s: unknown raid scene '%s' (not in registry.json)"
                 % (rid, raid.get("scene")))
        for key in ("x", "y"):
            v = raid.get(key)
            if not isinstance(v, int) or isinstance(v, bool):
                fail("%s: raid.%s must be an integer" % (rid, key))
        rw, rh = load_level_size(raid["scene"])
        if not (0 <= raid["x"] < rw and 0 <= raid["y"] < rh):
            fail("%s: raid spawn (%d,%d) outside %dx%d level"
                 % (rid, raid["x"], raid["y"], rw, rh))
        if raid["scene"] not in _arena_docs:
            for _p in LEVELS_DIR.glob("*.json"):
                try:
                    _d = json.loads(_p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if _d.get("id") == raid["scene"]:
                    _arena_docs[raid["scene"]] = _d
                    break
        if raid["scene"] not in _arena_docs:
            fail("%s: raid arena level file for '%s' not found or "
                 "unreadable" % (rid, raid["scene"]))
        _arena = _arena_docs[raid["scene"]]
        _arena_music = _arena.get("map", {}).get("music")
        if not isinstance(_arena_music, str) or not _arena_music.startswith("MUSIC_"):
            fail("%s: raid arena '%s' has no MUSIC_* track (got %r)"
                 % (rid, raid["scene"], _arena_music))
        doc["raid_music"] = _arena_music
        doc["raid_scene"] = scenes[raid["scene"]]
        doc["raid_x"] = raid["x"]
        doc["raid_y"] = raid["y"]
        # Raid kill quota: the gate lets the hero leave once at most
        # floor(20%) of the arena's hostiles remain standing, i.e. at
        # least ceil(80%) are defeated.  One byte, computed here so the
        # ROM never divides (AGENTS.md 52.18).
        _foes = [o for o in _arena.get("objects", [])
                 if isinstance(o, dict)
                 and "HOSTILE" in o.get("properties", {}).get("flags", [])]
        doc["raid_max_left"] = len(_foes) - (4 * len(_foes) + 4) // 5
        # The spawn must be free (no actor stacked on it).
        for _o in _arena.get("objects", []):
            _pos = _o.get("position", {}) if isinstance(_o, dict) else {}
            if _pos.get("x") == raid["x"] and _pos.get("y") == raid["y"]:
                fail("%s: raid spawn (%d,%d) is occupied by '%s'"
                     % (rid, raid["x"], raid["y"], _o.get("id")))
        # ... and walkable under the same collision rules as the ROM
        # (shared derive_collision, not a reimplementation).  An unknown
        # tileset fails here instead of deriving from an empty table.
        _tileset_id = _arena.get("map", {}).get("tileset")
        if _tileset_id not in _tilesets:
            fail("%s: raid arena '%s' uses unknown tileset '%s'"
                 % (rid, raid["scene"], _tileset_id))
        _tileset = _tilesets[_tileset_id]
        _grid = derive_collision(_arena, _tileset)
        if not _grid[raid["y"]][raid["x"]]:
            fail("%s: raid spawn (%d,%d) is not walkable in '%s'"
                 % (rid, raid["x"], raid["y"], raid["scene"]))
        # Same-biome check (fail closed: unknown origins fail, never skip).
        # Swamp shares the desolate raid arena (arena_ashfield) until a
        # dedicated swamp arena exists.
        _BIOME_TILESET = {"forest": ("forest",), "village": ("village",),
                          "desolate": ("desolate_landscape",),
                          "swamp": ("swamp", "desolate_landscape"),
                          "snow": ("snow",)}
        if doc["origin_biome"] not in _BIOME_TILESET:
            fail("%s: origin_biome '%s' has no raid-biome mapping"
                 % (rid, doc["origin_biome"]))
        _want = _BIOME_TILESET[doc["origin_biome"]]
        _arena_tileset = _arena.get("map", {}).get("tileset")
        if _arena_tileset not in _want:
            fail("%s: raid arena '%s' tileset '%s' is not origin biome '%s'"
                 % (rid, raid["scene"], _arena_tileset, doc["origin_biome"]))
        supply = doc.get("supply")
        if not isinstance(supply, dict):
            fail("%s: supply must be an object with provisions_price"
                 % rid)
        for key in ("provisions_price", "provisions_per_day"):
            v = supply.get(key)
            if not isinstance(v, int) or not (0 <= v <= 255):
                fail("%s: supply.%s must be 0..255" % (rid, key))
        gt = supply.get("gear_tier")
        if not isinstance(gt, int) or isinstance(gt, bool) \
                or not (1 <= gt <= 3):
            fail("%s: supply.gear_tier must be 1..3 (this road's "
                 "merchant stocks exactly that tier per slot)" % rid)
        camp = doc.get("camp")
        if not isinstance(camp, dict):
            fail("%s: camp needs hunt/rest/starve/study" % rid)
        hunt = camp.get("hunt")
        if not isinstance(hunt, dict):
            fail("%s: camp.hunt must be an object" % rid)
        for key, lo, hi in (("provisions_min", 0, 30), ("provisions_max", 0, 30),
                             ("delay_min", 0, 10), ("delay_max", 0, 10),
                             ("jackpot_min", 0, 60), ("jackpot_max", 0, 60),
                             ("jackpot_chance", 0, 100)):
            v = hunt.get(key)
            if not isinstance(v, int) or not (lo <= v <= hi):
                fail("%s: camp.hunt.%s must be %d..%d" % (rid, key, lo, hi))
        if hunt["provisions_max"] < hunt["provisions_min"]:
            fail("%s: camp.hunt.provisions_max < provisions_min" % rid)
        if hunt["jackpot_max"] < hunt["jackpot_min"]:
            fail("%s: camp.hunt.jackpot_max < jackpot_min" % rid)
        if hunt["delay_max"] < hunt["delay_min"]:
            fail("%s: camp.hunt.delay_max < delay_min" % rid)
        rest = camp.get("rest")
        if not isinstance(rest, dict):
            fail("%s: camp.rest must be an object" % rid)
        for key, lo, hi in (("heal", 0, 30), ("delay", 0, 10)):
            v = rest.get(key)
            if not isinstance(v, int) or not (lo <= v <= hi):
                fail("%s: camp.rest.%s must be %d..%d" % (rid, key, lo, hi))
        starve = camp.get("starve")
        if not isinstance(starve, dict):
            fail("%s: camp.starve must be an object" % rid)
        for key, lo, hi in (("provisions_hp", 0, 30), ("provisions_every", 1, 10)):
            v = starve.get(key)
            if not isinstance(v, int) or not (lo <= v <= hi):
                fail("%s: camp.starve.%s must be %d..%d"
                     % (rid, key, lo, hi))
        study = camp.get("study")
        if not isinstance(study, dict):
            fail("%s: camp.study must be an object" % rid)
        for key in ("save_min", "save_max"):
            v = study.get(key)
            if not isinstance(v, int) or not (0 <= v <= 20):
                fail("%s: camp.study.%s must be 0..20" % (rid, key))
        if study["save_max"] < study["save_min"]:
            fail("%s: camp.study.save_max < save_min" % rid)
        for key in ("lost_min", "lost_max"):
            v = study.get(key)
            if not isinstance(v, int) or not (0 <= v <= 10):
                fail("%s: camp.study.%s must be 0..10" % (rid, key))
        if study["lost_max"] < study["lost_min"]:
            fail("%s: camp.study.lost_max < lost_min" % rid)
        for key in ("provisions",):
            v = study.get(key)
            if not isinstance(v, int) or not (0 <= v <= 30):
                fail("%s: camp.study.%s must be 0..30" % (rid, key))
        # Quartermaster camps (optional; absent = no traders, every
        # camp is SLEEP-only).  Lists 0-based camp indices in reach
        # order that gain the PROV row (bulk buy at the route price).
        # Compiled into the camp_merchants bitmask (16 camps max);
        # cross-checked against the foot method's camp count below.
        camps = doc.get("camps", [])
        if not isinstance(camps, list):
            fail("%s: camps must be a list of camp indices" % rid)
        if len(camps) > TRAVEL_DOT_MAX:
            fail("%s: camps lists %d indices (%d camps max)"
                 % (rid, len(camps), TRAVEL_DOT_MAX))
        mask = 0
        seen_camps = set()
        for c in camps:
            if not isinstance(c, int) or isinstance(c, bool) or \
                    not (0 <= c < TRAVEL_DOT_MAX):
                fail("%s: camps indices must be 0..%d (got %r)"
                     % (rid, TRAVEL_DOT_MAX - 1, c))
            if c in seen_camps:
                fail("%s: duplicate camp index %d in camps" % (rid, c))
            seen_camps.add(c)
            mask |= (1 << c)
        doc["camp_merchants"] = mask
        # Indicative trip length in days (board estimate only; the
        # actual count tallies up and settles at arrival).
        est = doc.get("days", None)
        if not isinstance(est, int) or isinstance(est, bool) or \
                not (1 <= est <= 30):
            fail("%s: days must be an indicative 1..30 (got %r)"
                 % (rid, est))
        doc["est_days"] = est
        # Per-leg marker distance range in ticks (optional; defaults
        # to the global 5..12): floored at TRAVEL_MARKER_FLOOR (3).
        mmin = doc.get("marker_min", 5)
        mmax = doc.get("marker_max", 12)
        for v, name in ((mmin, "marker_min"), (mmax, "marker_max")):
            if not isinstance(v, int) or isinstance(v, bool) or \
                    not (TRAVEL_MARKER_FLOOR <= v <= 30):
                fail("%s: %s must be %d..30 (got %r)"
                     % (rid, name, TRAVEL_MARKER_FLOOR, v))
        if mmin > mmax:
            fail("%s: marker_min %d > marker_max %d"
                 % (rid, mmin, mmax))
        doc["marker_min"] = mmin
        doc["marker_max"] = mmax
        # Short destination label for the voyage-board TO: row (optional;
        # defaults to the first word of the route name, <= 8 ASCII chars).
        dname = doc.get("destination_name", None)
        if dname is None:
            dname = doc["name"].split()[0][:TRAVEL_DEST_LEN]
        if not isinstance(dname, str) or not (1 <= len(dname) <= TRAVEL_DEST_LEN):
            fail("%s: destination_name must be 1..%d chars (got %r)"
                 % (rid, TRAVEL_DEST_LEN, dname))
        if any(ord(ch) < 0x20 or ord(ch) > 0x7E for ch in dname):
            fail("%s: destination_name must be printable ASCII (got %r)"
                 % (rid, dname))
        doc["dest_name"] = dname
        # Ambient weather table (optional; absent = no weather system
        # on this road).  Per-weather roll weight + stay/decay fifths
        # (chance the condition holds tomorrow, minus decay per
        # consecutive day held: clear stays 4/5 forever with stay 4
        # decay 0, rain fades 4/5 3/5 2/5 1/5 with stay 4 decay 1) +
        # extra provisions burned per day + hunt jackpot-chance delta.
        # Weights differ per road, so each act gets its own climate
        # (desert roads run hot with no rain or fog, northern roads
        # snow).  weather_max_shifts (default 1) caps how many times
        # the weather may change in one trip: a trip holds at most
        # two conditions (e.g. rainy then sunny, never sunny rainy
        # sunny again).
        wx = doc.get("weather", None)
        wxrow = {}
        if wx is None:
            wxrow = {n: {"weight": 0, "stay": 0, "decay": 0,
                         "provisions": 0, "hunt": 0} for n in WEATHER_NAMES}
        else:
            if not isinstance(wx, dict):
                fail("%s: weather must be an object keyed by weather "
                     "name" % rid)
            for k in wx.keys():
                if k not in WEATHER_ID:
                    fail("%s: weather unknown weather '%s'" % (rid, k))
            for n in WEATHER_NAMES:
                entry = wx.get(n, {})
                if not isinstance(entry, dict):
                    fail("%s: weather.%s must be an object" % (rid, n))
                for key in entry.keys():
                    if key not in ("weight", "stay", "decay",
                                   "provisions", "hunt"):
                        fail("%s: weather.%s unknown key '%s' (expected "
                             "weight/stay/decay/provisions/hunt)"
                             % (rid, n, key))
                wgt = entry.get("weight", 0)
                if not isinstance(wgt, int) or not (0 <= wgt <= 255):
                    fail("%s: weather.%s.weight must be 0..255"
                         % (rid, n))
                for key in ("stay", "decay"):
                    if key not in entry:
                        if wgt > 0:
                            fail("%s: weather.%s.%s is required on a "
                                 "rolled weather (0..5 fifths chance the "
                                 "weather holds tomorrow)" % (rid, n, key))
                        continue
                    v = entry[key]
                    if not isinstance(v, int) or not (0 <= v <= 5):
                        fail("%s: weather.%s.%s must be 0..5 fifths "
                             "(chance out of 5 the weather holds tomorrow)"
                             % (rid, n, key))
                for key in ("provisions",):
                    v = entry.get(key, 0)
                    if not isinstance(v, int) or not (-10 <= v <= 10):
                        fail("%s: weather.%s.%s must be -10..10"
                             % (rid, n, key))
                for key in ("hunt",):
                    v = entry.get(key, 0)
                    if not isinstance(v, int) or not (-100 <= v <= 100):
                        fail("%s: weather.%s.%s must be -100..100"
                             % (rid, n, key))
                wxrow[n] = {"weight": wgt,
                            "stay": entry.get("stay", 0),
                            "decay": entry.get("decay", 0),
                            "provisions": entry.get("provisions", 0),
                            "hunt": entry.get("hunt", 0)}
            wsum = sum(wxrow[n]["weight"] for n in WEATHER_NAMES)
            if wsum > 255:
                fail("%s: weather weights sum to %d (max 255, fixed-bank "
                     "rejection sampling)" % (rid, wsum))
        doc["weather_row"] = wxrow
        max_shifts = doc.get("weather_max_shifts", 1)
        if not isinstance(max_shifts, int) or not (0 <= max_shifts <= 255):
            fail("%s: weather_max_shifts must be 0..255 (max weather "
                 "changes per trip, default 1)" % rid)
        doc["weather_max_shifts"] = max_shifts
        act = doc.get("act")
        if not isinstance(act, int) or not (1 <= act <= 9):
            fail("%s: act must be 1..9 (the act this road belongs to)"
                 % rid)
        doc["act"] = act
        methods = doc.get("methods")
        if not isinstance(methods, list) or \
                not (1 <= len(methods) <= TRAVEL_METHODS_MAX):
            fail("%s: methods must list 1..%d entries"
                 % (rid, TRAVEL_METHODS_MAX))
        mseen = set()
        for m in methods:
            mid = m.get("id")
            if not mid or mid in mseen:
                fail("%s: method missing or duplicate id" % rid)
            mseen.add(mid)
            if not isinstance(m.get("name"), str) or \
                    len(m["name"]) > TRAVEL_NAME_LEN:
                fail("%s/%s: method name max %d chars"
                     % (rid, mid, TRAVEL_NAME_LEN))
            check_text("method name", m.get("name"), rid + "/" + mid)
            cost = m.get("cost_gold")
            if not isinstance(cost, int) or not (0 <= cost <= 30000):
                fail("%s/%s: cost_gold must be 0..30000" % (rid, mid))
            for key, lo, hi in (("steps", 0, TRAVEL_DOT_MAX), ("frequency", 0, 255),
                                 ("surprise_frequency", 0, 255)):
                v = m.get(key)
                if not isinstance(v, int) or isinstance(v, bool) or \
                        not (lo <= v <= hi):
                    fail("%s/%s: %s must be %d..%d"
                         % (rid, mid, key, lo, hi))
            pool = m.get("pool")
            if not isinstance(pool, list) or len(pool) > TRAVEL_POOL_MAX:
                fail("%s/%s: pool must list 0..%d entries"
                     % (rid, mid, TRAVEL_POOL_MAX))
            surprise = m.get("surprise_pool")
            if not isinstance(surprise, list) or \
                    len(surprise) > TRAVEL_SURPRISE_MAX:
                fail("%s/%s: surprise_pool must list 0..%d entries"
                     % (rid, mid, TRAVEL_SURPRISE_MAX))
            if m["steps"] == 0 and (pool or m["frequency"] > 0 or
                                    surprise or
                                    m["surprise_frequency"] > 0):
                fail("%s/%s: instant (0 steps) methods run no events"
                     % (rid, mid))
            if m["steps"] > 0 and not pool:
                fail("%s/%s: foot methods need a non-empty marker pool"
                     % (rid, mid))
            if m["surprise_frequency"] > 0 and not surprise:
                fail("%s/%s: surprise_frequency>0 needs a non-empty surprise_pool"
                     % (rid, mid))

            def check_pool(entries, label):
                wsum = 0
                for entry in entries:
                    if entry.get("event") not in event_ids:
                        fail("%s/%s: unknown event '%s' in %s"
                             % (rid, mid, entry.get("event"), label))
                    if doc["act"] not in event_acts[entry["event"]]:
                        fail("%s/%s: event '%s' is acts %s, road is act %d"
                             % (rid, mid, entry["event"],
                                event_acts[entry["event"]], doc["act"]))
                    wgt = entry.get("weight")
                    if not isinstance(wgt, int) or not (1 <= wgt <= 255):
                        fail("%s/%s: %s weight must be 1..255"
                             % (rid, mid, label))
                    wsum += wgt
                if wsum > 255:
                    fail("%s/%s: %s weights sum to %d (max 255, "
                         "fixed-bank rejection sampling)"
                         % (rid, mid, label, wsum))

            check_pool(pool, "pool")
            check_pool(surprise, "surprise_pool")
            m["surprise_pool"] = surprise
            allowed = [n for n in WEATHER_NAMES if wxrow[n]["weight"] > 0]
            if not allowed:
                # Climateless road: NONE admits only ungated events, so
                # a gated pool entry could never stage (dead content).
                for entry in pool + surprise:
                    if event_masks[entry["event"]] != 0xFF:
                        fail("%s/%s: event '%s' is weather-gated but the "
                             "road has no climate (it could never stage)"
                             % (rid, mid, entry["event"]))
                continue
            # Every weather the road allows must keep at least one
            # admissible pool event, or the road would march eventless
            # whenever that weather holds (weather-gated events filter
            # the pool at stage time).  Instant methods run no events
            # at all, so an empty pool is exempt.  The weight filter
            # mirrors the runtime sum: a zero-weight entry stages
            # nothing, so it must not satisfy the coverage check.
            if pool:
                for n in allowed:
                    bit = 1 << WEATHER_ID[n]
                    ok = False
                    for entry in pool:
                        if entry["weight"] > 0 and \
                                event_masks[entry["event"]] & bit:
                            ok = True
                            break
                    if not ok:
                        fail("%s/%s: no pool event stages in weather '%s' "
                             "(every pool event is gated to other weathers)"
                             % (rid, mid, n))
            # The starving-party ambush picker draws battles from the
            # surprise pool the same way, so every allowed weather
            # needs at least one admissible battle there too (an
            # empty pick falls through to the hunger message, never
            # a softlock, but a weather with no ambush at all would
            # be a silent content gap).  An empty surprise pool is an
            # explicit no-ambush road and is exempt.
            if surprise:
                for n in allowed:
                    bit = 1 << WEATHER_ID[n]
                    ok = False
                    for entry in surprise:
                        if event_kinds[entry["event"]] == "battle" and \
                                event_masks[entry["event"]] & bit:
                            ok = True
                            break
                    if not ok:
                        fail("%s/%s: no surprise-pool battle stages in "
                             "weather '%s' (every battle is gated to other "
                             "weathers)" % (rid, mid, n))
            # Dead-content warning: a pooled event gated only to
            # weathers the road never rolls can never stage (e.g. a
            # rain-only event on a road with rain weight 0).  Not a
            # failure -- the coverage checks above already pin every
            # allowed weather -- but it is almost certainly a content
            # mistake, so say so loudly.
            allowed_bits = 0
            for n in allowed:
                allowed_bits |= (1 << WEATHER_ID[n])
            for label, entries in (("pool", pool),
                                   ("surprise_pool", surprise)):
                for entry in entries:
                    if (event_masks[entry["event"]] & allowed_bits) == 0:
                        print("journey_compile: warning: %s/%s: event "
                              "'%s' in %s is gated to weathers this road "
                              "never rolls (dead content)"
                              % (rid, mid, entry["event"], label),
                              file=sys.stderr)
        max_steps = max(m["steps"] for m in methods)
        max_camps = max(0, max_steps - 1)
        for c in camps:
            if c >= max_camps:
                fail("%s: camp index %d out of range for %d-step road "
                     "(valid 0..%d)" % (rid, c, max_steps, max_camps - 1))
        routes.append(doc)
    if not routes:
        fail("no routes in journeys/routes/")
    if len(routes) > 255:
        fail("too many routes (%d, max 255)" % len(routes))
    return routes


def emit_outcome(lines, indent, label, doc, event_index):
    """Emit one TravelOutcome initializer."""
    if doc is None:
        lines.append('%s{ "", 255, 0, 0, 0, 0, 0, 0, 0 },' % indent)
        return
    ref = doc.get("battle", None)
    idx = event_index[ref] if ref is not None else 255
    lines.append("%s{ /* %s */" % (indent, label))
    lines.append("%s    %s, /* text */" % (indent, c_str(doc["text"])))
    lines.append("%s    %d, /* battle or 255 */" % (indent, idx))
    lines.append("%s    %d, /* gold */" % (indent, doc.get("gold", 0)))
    for key in ("provisions", "heal", "hurt", "delay", "save", "days"):
        lines.append("%s    %d, /* %s */" % (indent, doc.get(key, 0), key))
    lines.append("%s}," % indent)


def _compute_method_danger(doc, m, events_by_id):
    """Compile-time danger rating (0..TRAVEL_DANGER_MAX skulls) derived from
    a method's real gameplay risk: combat rate & enemy HP across pool +
    surprise_pool, nightfall pressure (marker_min..marker_max), and
    climate/starvation attrition.  Instant methods (steps == 0) score 0."""
    steps = m["steps"]
    freq = m["frequency"]
    sfreq = m.get("surprise_frequency", 0)
    if steps == 0 or (freq == 0 and sfreq == 0):
        return 0
    pool = m["pool"]
    tot_w = sum(e["weight"] for e in pool)
    b_w = 0
    hp_sum = 0.0
    for e in pool:
        ev = events_by_id[e["event"]]
        if ev["kind"] == "battle":
            b_w += e["weight"]
            hp_sum += e["weight"] * ev["enemy_hp"]
    pool_b_share = (b_w / tot_w) if tot_w > 0 else 0.0
    sp = m.get("surprise_pool", [])
    sp_tot = sum(e["weight"] for e in sp)
    sp_b_w = 0
    sp_hp_sum = 0.0
    for e in sp:
        ev = events_by_id[e["event"]]
        if ev["kind"] == "battle":
            sp_b_w += e["weight"]
            sp_hp_sum += e["weight"] * ev["enemy_hp"]
    sp_b_share = (sp_b_w / sp_tot) if sp_tot > 0 else 0.0
    all_b_w = b_w + sp_b_w
    avg_hp = ((hp_sum + sp_hp_sum) / all_b_w) if all_b_w > 0 else 10.0
    eff_combat = (freq * pool_b_share + sfreq * sp_b_share) * (avg_hp / 10.0)
    avg_leg = 0.5 * (doc["marker_min"] + doc["marker_max"])
    night_risk = max(0.0, (avg_leg - 10.0) / 8.0)
    wr = doc.get("weather") or {}
    w_tot = sum(wr.get(n, {}).get("weight", 0) for n in WEATHER_NAMES)
    avg_wx_prov = (
        sum(wr.get(n, {}).get("weight", 0) * wr.get(n, {}).get("provisions", 0)
            for n in WEATHER_NAMES) / w_tot
        if w_tot > 0 else 0.0
    )
    attrition = doc["supply"]["provisions_per_day"] + avg_wx_prov
    if doc["camp"]["starve"]["provisions_every"] <= 1:
        attrition += 2.0
    raw = eff_combat * 0.22 + night_risk * 1.0 + max(0.0, attrition - 3.5) * 0.35
    if raw < 2.2:
        return 1
    if raw < 3.0:
        return 2
    if raw < 4.0:
        return 3
    return TRAVEL_DANGER_MAX


def emit(routes, events, scenes, battle_ids):
    event_index = {e["id"]: i for i, e in enumerate(events)}
    events_by_id = {e["id"]: e for e in events}
    lines = []
    lines.append("/**")
    lines.append(" * Generated by journey_compile.py.")
    lines.append(" * Do not edit directly -- edit the journeys JSON and re-run.")
    lines.append(" * Linked into the travel-demo ROM only (TRAVEL_SRCS).")
    lines.append(" */")
    lines.append("")
    lines.append('#include "travel.h"')
    lines.append('#include "banked.h"')
    lines.append('#include "game.h"')
    lines.append('#include "game_ids.h"')
    lines.append('#include "audio.h"')
    lines.append('#include <stddef.h>')
    lines.append("")
    lines.append("#pragma bank %d" % TRAVEL_BANK)
    lines.append("")
    lines.append("/* Layout pins: the JSON above mirrors travel.h field order.")
    lines.append(" * A travel.h drift fails the compile loudly here, never")
    lines.append(" * silently (and travel_layout.json keeps the verifier")
    lines.append(" * from hardcoding offsets). */")
    for struct, field, off in LAYOUT_FIELDS:
        lines.append("typedef char travel_layout_ck_%s_%s"
                     "[offsetof(%s, %s) == %d ? 1 : -1];"
                     % (struct, field, struct, field, off))
    for struct, size in LAYOUT_SIZES:
        lines.append("typedef char travel_layout_ck_sizeof_%s"
                     "[sizeof(%s) == %d ? 1 : -1];"
                     % (struct, struct, size))
    lines.append("")
    lines.append("const TravelRoute g_travel_routes[] = {")
    for doc in routes:
        lines.append("    { /* %s */" % doc["id"])
        lines.append("        %s, /* name */" % c_str(doc["name"]))
        lines.append("        %d, /* dest_scene (%s) */"
                     % (scenes[doc["destination"]], doc["destination"]))
        lines.append("        %d, /* act (road act) */" % doc["act"])
        lines.append("        %d, %d, /* dest_x, dest_y */"
                     % (doc["dest_x"], doc["dest_y"]))
        lines.append("        %d, /* raid_scene (%s) */"
                     % (doc["raid_scene"], doc["raid"]["scene"]))
        lines.append("        %d, /* raid_x */" % doc["raid_x"])
        lines.append("        %d, /* raid_y */" % doc["raid_y"])
        lines.append("        %s, /* raid_music (arena track) */" % doc["raid_music"])
        lines.append("        %d, /* raid_max_left (hostiles allowed alive) */"
                     % doc["raid_max_left"])
        lines.append("        %d, /* provisions_price */" % doc["supply"]["provisions_price"])
        lines.append("        %d, /* provisions_per_day */" % doc["supply"]["provisions_per_day"])
        lines.append("        %d, /* hunt_prov_min */" % doc["camp"]["hunt"]["provisions_min"])
        lines.append("        %d, /* hunt_prov_max */" % doc["camp"]["hunt"]["provisions_max"])
        lines.append("        %d, /* hunt_jackpot_min */" % doc["camp"]["hunt"]["jackpot_min"])
        lines.append("        %d, /* hunt_jackpot_max */" % doc["camp"]["hunt"]["jackpot_max"])
        lines.append("        %d, /* hunt_jackpot_chance */" % doc["camp"]["hunt"]["jackpot_chance"])
        lines.append("        %d, /* starve_prov_hp */" % doc["camp"]["starve"]["provisions_hp"])
        lines.append("        %d, /* starve_prov_every */" % doc["camp"]["starve"]["provisions_every"])
        lines.append("        %d, /* hunt_delay_min */" % doc["camp"]["hunt"]["delay_min"])
        lines.append("        %d, /* hunt_delay_max */" % doc["camp"]["hunt"]["delay_max"])
        lines.append("        %d, /* rest_heal */" % doc["camp"]["rest"]["heal"])
        lines.append("        %d, /* rest_delay */" % doc["camp"]["rest"]["delay"])
        lines.append("        %d, /* study_save_min */" % doc["camp"]["study"]["save_min"])
        lines.append("        %d, /* study_save_max */" % doc["camp"]["study"]["save_max"])
        lines.append("        %d, /* study_lost_min */" % doc["camp"]["study"]["lost_min"])
        lines.append("        %d, /* study_lost_max */" % doc["camp"]["study"]["lost_max"])
        lines.append("        %d, /* study_prov */" % doc["camp"]["study"]["provisions"])
        wr = doc["weather_row"]
        lines.append("        { %s }, /* weather_weight (clear..fog) */"
                     % ", ".join(str(wr[n]["weight"]) for n in WEATHER_NAMES))
        lines.append("        { %s }, /* weather_stay (fifths) */"
                     % ", ".join(str(wr[n]["stay"]) for n in WEATHER_NAMES))
        lines.append("        { %s }, /* weather_decay (fifths/day) */"
                     % ", ".join(str(wr[n]["decay"]) for n in WEATHER_NAMES))
        lines.append("        { %s }, /* weather_prov (extra/day) */"
                     % ", ".join(str(wr[n]["provisions"]) for n in WEATHER_NAMES))
        lines.append("        { %s }, /* weather_hunt (jackpot-chance delta) */"
                     % ", ".join(str(wr[n]["hunt"]) for n in WEATHER_NAMES))
        lines.append("        %d, /* weather_max_shifts (changes/trip) */"
                     % doc["weather_max_shifts"])
        lines.append("        %d, /* method_count */" % len(doc["methods"]))
        lines.append("        %d, /* gear_tier (this road's merchant stock) */"
                     % doc["supply"]["gear_tier"])
        lines.append("        {")
        for m in doc["methods"]:
            pool = m["pool"]
            ev = ", ".join(str(event_index[e["event"]]) for e in pool)
            wt = ", ".join(str(e["weight"]) for e in pool)
            pad = ["0"] * (TRAVEL_POOL_MAX - len(pool))
            ev += (", " + ", ".join(pad)) if pad else ""
            wt += (", " + ", ".join(pad)) if pad else ""
            if not pool:
                ev = ", ".join(pad)
                wt = ", ".join(pad)
            surprise = m["surprise_pool"]
            sev = ", ".join(str(event_index[e["event"]]) for e in surprise)
            swt = ", ".join(str(e["weight"]) for e in surprise)
            spad = ["0"] * (TRAVEL_SURPRISE_MAX - len(surprise))
            sev += (", " + ", ".join(spad)) if spad else ""
            swt += (", " + ", ".join(spad)) if spad else ""
            if not surprise:
                sev = ", ".join(spad)
                swt = ", ".join(spad)
            lines.append("            { /* %s */" % m["id"])
            lines.append("                %s, /* name */" % c_str(m["name"]))
            lines.append("                %d, /* cost_gold */" % m["cost_gold"])
            lines.append("                %d, /* steps (0 = instant) */"
                         % m["steps"])
            lines.append("                %d, /* frequency (open-road event rolls) */"
                         % m["frequency"])
            lines.append("                %d, /* pool_count (markers) */" % len(pool))
            lines.append("                { %s }, /* pool_event */" % ev)
            lines.append("                { %s }, /* pool_weight */" % wt)
            lines.append("                %d, /* surprise_count */"
                         % len(surprise))
            lines.append("                { %s }, /* surprise_event */" % sev)
            lines.append("                { %s }, /* surprise_weight */" % swt)
            lines.append("                %d, /* danger (0..%d skulls, compiled) */"
                         % (_compute_method_danger(doc, m, events_by_id),
                            TRAVEL_DANGER_MAX))
            lines.append("            },")
        for _ in range(TRAVEL_METHODS_MAX - len(doc["methods"])):
            lines.append('            { "", 0, 0, 0, 0, { 0 }, { 0 }, 0, { 0 }, { 0 }, 0 },')
        lines.append("        },")
        lines.append("        0x%04X, /* camp_merchants bitmask */"
                     % doc["camp_merchants"])
        lines.append("        %d, /* est_days (indicative board estimate) */"
                     % doc["est_days"])
        lines.append("        %d, /* marker_min (dawn roll range) */"
                     % doc["marker_min"])
        lines.append("        %d, /* marker_max (dawn roll range) */"
                     % doc["marker_max"])
        lines.append("        %s, /* dest_name (voyage-board TO: label) */"
                     % c_str(doc["dest_name"]))
        lines.append("    },")
    lines.append("};")
    lines.append("")
    lines.append("const uint8_t g_travel_route_count = %d;" % len(routes))
    lines.append("")
    lines.append("const TravelEvent g_travel_events[] = {")
    for e in events:
        lines.append("    { /* %s */" % e["id"])
        if e["kind"] == "battle":
            lines.append("        TRAVEL_EVENT_BATTLE,")
            lines.append("        %d, /* battle (%s) */"
                         % (battle_ids[e["battle"]], e["battle"]))
            lines.append("        %s, /* enemy_name */" % c_str(e["enemy_name"]))
            lines.append("        %d, /* enemy_hp */" % e["enemy_hp"])
            lines.append("        %d, /* victory_gold */" % e["victory_gold"])
            lines.append("        %d, /* victory_days */" % e["victory_days"])
            lines.append("        %d, /* victory_provisions */" % e["victory_provisions"])
            lines.append("        %d, /* late_enemy_hp */" % e["late_hp"])
            lines.append("        %s, /* text */" % c_str(e["text"]))
            lines.append("        %d, /* weather_mask (admissible weathers) */"
                         % e["weather_mask"])
            lines.append('        { "", "" }, /* opt_label (unused) */')
            lines.append("        { 0, 0 }, /* opt_risk (unused) */")
            lines.append("        {")
            emit_outcome(lines, "            ", "opt1", None, event_index)
            emit_outcome(lines, "            ", "opt2", None, event_index)
            lines.append("        },")
        elif e["kind"] == "ruins":
            lines.append("        TRAVEL_EVENT_RUINS,")
            lines.append("        0, /* battle */")
            lines.append('        "", /* enemy_name (unused) */')
            lines.append("        0, /* enemy_hp */")
            lines.append("        0, /* victory_gold (unused) */")
            lines.append("        0, /* victory_days (unused) */")
            lines.append("        0, /* victory_provisions (unused) */")
            lines.append("        0, /* late_enemy_hp (unused) */")
            lines.append("        %s, /* text */" % c_str(e["text"]))
            lines.append("        %d, /* weather_mask (admissible weathers) */"
                         % e["weather_mask"])
            lines.append('        { "", "" }, /* opt_label (unused) */')
            lines.append("        { 0, 0 }, /* opt_risk (unused) */")
            lines.append("        {")
            emit_outcome(lines, "            ", "explore",
                         {"text": e["help_text"]}, event_index)
            emit_outcome(lines, "            ", "ignore",
                         {"text": e["ignore_text"]}, event_index)
            lines.append("        },")
        else:
            lines.append("        TRAVEL_EVENT_CHOICE,")
            lines.append("        0, /* battle */")
            lines.append('        "", /* enemy_name (unused) */')
            lines.append("        0, /* enemy_hp */")
            lines.append("        0, /* victory_gold (unused) */")
            lines.append("        0, /* victory_days (unused) */")
            lines.append("        0, /* victory_provisions (unused) */")
            lines.append("        0, /* late_enemy_hp (unused) */")
            lines.append("        %s, /* text */" % c_str(e["text"]))
            lines.append("        %d, /* weather_mask (admissible weathers) */"
                         % e["weather_mask"])
            doc = e["doc"]
            lines.append("        { %s, %s }, /* opt_label */"
                         % (c_str(doc["opt1"]), c_str(doc["opt2"])))
            vals = [doc[opt + "_effects"]["risk"] * 256 // 100
                    for opt in ("opt1", "opt2")]
            lines.append("        { %d, %d }, /* opt_risk (50/50 pre-scaled) */"
                         % (vals[0], vals[1]))
            lines.append("        {")
            for opt in ("opt1", "opt2"):
                emit_outcome(lines, "            ", opt + " ok",
                             doc[opt + "_effects"], event_index)
            lines.append("        },")
        lines.append("    },")
    lines.append("};")
    lines.append("")
    lines.append("const uint8_t g_travel_event_count = %d;" % len(events))
    lines.append("")
    lines.append(emit_fail_body(events, event_index))
    lines.append(emit_wxmod_body(events, event_index))
    return "\n".join(lines)


def emit_wx_apply_body():
    # Bank-14 applicator + weather-gated pool pickers live in a real C
    # include file next to travel_content.c (keeps C out of Python strings).
    return '\n#include "travel_bank14_logic.inc"\n'


def emit_fail_body(events, event_index):
    lines = []
    lines.append("/* Fail branches: same order as g_travel_events. */")
    lines.append("const TravelEventFail g_travel_event_fails[] = {")
    for e in events:
        lines.append("    { { /* %s */" % e["id"])
        if e["kind"] == "choice":
            doc = e["doc"]
            for opt in ("opt1", "opt2"):
                emit_outcome(lines, "        ", opt + " fail",
                             doc[opt + "_effects"]["fail"], event_index)
        else:
            emit_outcome(lines, "        ", "opt1", None, event_index)
            emit_outcome(lines, "        ", "opt2", None, event_index)
        lines.append("    } },")
    lines.append("};")
    lines.append("")
    lines.append("const uint8_t g_travel_event_fail_count = %d;"
                 % len(events))
    lines.append("")
    return "\n".join(lines)


def emit_wxmod_body(events, event_index):
    """Sparse weather-interaction table: one row per (event, option,
    weather) delta declared via opt_effects.wx.  The runtime bakes the
    active row into the staged event copy, so paint and resolve see
    the weather-sharpened numbers with no extra lookups."""
    rows = []
    for e in events:
        if e["kind"] != "choice":
            continue
        doc = e["doc"]
        for opt_i, opt in enumerate(("opt1", "opt2")):
            wx = doc[opt + "_effects"].get("wx", None)
            if not wx:
                continue
            for wname, mod in wx.items():
                rows.append((event_index[e["id"]], opt_i,
                             WEATHER_ID[wname], e["id"], opt, wname, mod))
    if len(rows) > 255:
        fail("too many weather mods (%d, max 255)" % len(rows))
    lines = []
    lines.append("/* Weather interactions: sparse (event, option, "
                 "weather) deltas. */")
    lines.append("const TravelWxMod g_travel_wxmods[] = {")
    if rows:
        for (eidx, opt_i, wid, eid, opt, wname, mod) in rows:
            lines.append("    { /* %s %s in %s */" % (eid, opt, wname))
            lines.append("        %d, /* event */" % eidx)
            lines.append("        %d, /* option (0 = opt1) */" % opt_i)
            lines.append("        %d, /* weather (%s) */" % (wid, wname))
            for key in ("hurt", "delay", "save", "days", "provisions"):
                lines.append("        %d, /* %s delta */"
                             % (mod.get(key, 0), key))
            lines.append("    },")
    else:
        lines.append("    { 255, 0, 0, 0, 0, 0, 0, 0 },")
    lines.append("};")
    lines.append("")
    lines.append("const uint8_t g_travel_wxmod_count = %d;" % len(rows))
    lines.append("")
    lines.append(emit_wx_apply_body())
    return "\n".join(lines)


def emit_route_ids(routes, events):
    lines = []
    lines.append("#ifndef TRAVEL_ROUTES_GENERATED_H")
    lines.append("#define TRAVEL_ROUTES_GENERATED_H")
    lines.append("")
    lines.append("/* Generated by journey_compile.py. Do not edit directly. */")
    for idx, doc in enumerate(routes):
        sym = "TRAVEL_ROUTE_" + re.sub(r"[^A-Z0-9]+", "_", doc["id"].upper()).strip("_")
        lines.append("#define %-32s %d" % (sym, idx))
    merch_idx = 255
    ruins_idx = 255
    for idx, e in enumerate(events):
        if e["id"] == "supply_merchant":
            merch_idx = idx
        elif e["id"] == "ruins_sight":
            ruins_idx = idx
    lines.append("#define %-32s %d" % ("TRAVEL_EVENT_SUPPLY_MERCHANT", merch_idx))
    lines.append("#define %-32s %d" % ("TRAVEL_EVENT_RUINS_SIGHT", ruins_idx))
    lines.append("")
    lines.append("#endif /* TRAVEL_ROUTES_GENERATED_H */")
    lines.append("")
    return "\n".join(lines)


def emit_layout(routes, events):
    """Test-readable struct offsets and table orders (travel_layout.json):
    the verifier derives every s_route address and event index from this
    instead of hardcoding them or scraping comments."""
    fields = {}
    for struct, field, off in LAYOUT_FIELDS:
        fields.setdefault(struct, {})[field] = off
    sizes = dict(LAYOUT_SIZES)
    methods = {}
    for doc in routes:
        methods[doc["id"]] = {m["id"]: i for i, m in enumerate(doc["methods"])}
    return json.dumps({"fields": fields, "sizes": sizes,
                       "methods": methods,
                       "route_order": [doc["id"] for doc in routes],
                       "event_order": [e["id"] for e in events]},
                      indent=2) + "\n"


def compile_all(out_path):
    battle_ids = load_battle_ids()
    scenes = load_registry()
    events = load_events(battle_ids)
    by_id = {e["id"]: e for e in events}
    for e in events:
        if e["kind"] != "choice":
            continue
        for opt in ("opt1", "opt2"):
            for branch in (e["doc"][opt + "_effects"],
                           e["doc"][opt + "_effects"]["fail"]):
                ref = branch.get("battle", None)
                if ref is not None and ref not in by_id:
                    fail("%s: %s_effects.battle '%s' is not an event"
                         % (e["id"], opt, ref))
                if ref is not None and by_id[ref]["kind"] != "battle":
                    fail("%s: %s_effects.battle '%s' is not a battle event"
                         % (e["id"], opt, ref))
    routes = load_routes(scenes, {e["id"] for e in events},
                         {e["id"]: e["acts"] for e in events},
                         {e["id"]: e["weather_mask"] for e in events},
                         {e["id"]: e["kind"] for e in events})
    for r in routes:
        for m in r["methods"]:
            for entry in m["pool"]:
                eid = entry["event"]
                if by_id[eid]["kind"] != "choice":
                    continue
                for opt in ("opt1", "opt2"):
                    for branch in (by_id[eid]["doc"][opt + "_effects"],
                                   by_id[eid]["doc"][opt + "_effects"]
                                   ["fail"]):
                        ref = branch.get("battle", None)
                        if ref is not None and \
                                r["act"] not in by_id[ref]["acts"]:
                            fail("%s: opt battle '%s' is acts %s, "
                                 "road is act %d"
                                 % (eid, ref, by_id[ref]["acts"], r["act"]))
    text = emit(routes, events, scenes, battle_ids)
    hdr = emit_route_ids(routes, events)
    layout = emit_layout(routes, events)
    if out_path is not None:
        out_path.write_text(text, encoding="utf-8")
        (out_path.parent / OUT_IDS_NAME).write_text(hdr, encoding="utf-8")
        (out_path.parent / OUT_LAYOUT_NAME).write_text(layout, encoding="utf-8")
    return text, hdr, layout


def run_selftest():
    """Compiler negative tests (no ROM build): each case stages a temp
    journeys tree and asserts compile_all either succeeds or fails
    with the expected message.  Run with --self-test."""
    import tempfile
    import io
    from contextlib import redirect_stderr
    global ROUTES_DIR, EVENTS_DIR, REGISTRY, LEVELS_DIR
    saved = (ROUTES_DIR, EVENTS_DIR, REGISTRY, LEVELS_DIR)

    CAMP = {
        "hunt": {"provisions_min": 2, "provisions_max": 8,
                 "delay_min": 0, "delay_max": 1,
                 "jackpot_min": 20, "jackpot_max": 30,
                 "jackpot_chance": 30},
        "rest": {"heal": 5, "delay": 1},
        "starve": {"provisions_hp": 5, "provisions_every": 2},
        "study": {"save_min": 0, "save_max": 2,
                  "lost_min": 0, "lost_max": 2, "provisions": 6},
    }

    def choice(eid, extra=None):
        opt = {"text": "DID IT.", "risk": 50,
               "fail": {"text": "NO DEAL."}}
        doc = {"id": eid, "kind": "choice", "text": "PROMPT HERE.",
               "opt1": "GO", "opt1_effects": dict(opt),
               "opt2": "STAY", "opt2_effects": dict(opt)}
        if extra:
            doc.update(extra)
        return doc

    def battle(eid, extra=None):
        doc = {"id": eid, "kind": "battle", "text": "AMBUSH HERE.",
               "battle": "BATTLE_SLIME", "enemy_name": "SLIME",
               "enemy_hp": 5, "victory_gold": 8, "victory_days": 1,
               "victory_provisions": 3, "late_enemy_hp": 9}
        if extra:
            doc.update(extra)
        return doc

    def route(rid, pool, surprise, weather, max_shifts=1, extra=None):
        doc = {"id": rid, "name": "TEST ROAD",
               "start": "SC1", "destination": "SC2",
               "origin_biome": "forest", "destination_biome": "village",
               "dest_x": 0, "dest_y": 0,
               "raid": {"scene": "ARENA", "x": 1, "y": 1},
               "supply": {"provisions_price": 2, "provisions_per_day": 2,
                          "gear_tier": 1},
               "camp": CAMP, "weather": weather,
               "weather_max_shifts": max_shifts,
               "days": 2,
               "methods": [{"id": "foot", "name": "WALK",
                            "cost_gold": 0, "steps": 4,
                            "frequency": 8, "pool": pool,
                            "surprise_pool": surprise,
                            "surprise_frequency": 8 if surprise else 0}],
               "act": 2}
        if extra:
            doc.update(extra)
        return doc

    CLEAR = {"weight": 100, "stay": 4, "decay": 0,
             "provisions": 0, "hunt": 0}

    results = []

    def attempt(label, route_docs, event_docs, expect=None, warn=None):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "levels").mkdir()
            (tmp / "routes").mkdir()
            (tmp / "events").mkdir()
            (tmp / "registry.json").write_text(
                json.dumps({"scenes": {"SC1": 0, "SC2": 1, "ARENA": 2,
                                       "WEIRD": 3, "GHOST": 4}}),
                encoding="utf-8")
            for sid in ("SC1", "SC2"):
                (tmp / "levels" / ("%s.json" % sid.lower())).write_text(
                    json.dumps({"id": sid,
                                "map": {"width": 20, "height": 18}}),
                    encoding="utf-8")
            # Raid-arena stand-in (forest biome, own track, one hostile
            # blocker at (5,5)): the raid block points here in every
            # positive case below.
            (tmp / "levels" / "arena.json").write_text(
                json.dumps({"id": "ARENA",
                            "map": {"width": 20, "height": 18,
                                    "tileset": "forest",
                                    "music": "MUSIC_OVERWORLD"},
                            "objects": [
                                {"id": "arena_dummy",
                                 "type": "enemy",
                                 "position": {"x": 5, "y": 5},
                                 "properties": {
                                     "flags": ["HOSTILE"]}}]}),
                encoding="utf-8")
            # Unknown tileset (negative case: no silent empty-table walk).
            (tmp / "levels" / "weird.json").write_text(
                json.dumps({"id": "WEIRD",
                            "map": {"width": 20, "height": 18,
                                    "tileset": "NOPE",
                                    "music": "MUSIC_OVERWORLD"}}),
                encoding="utf-8")
            for rid, doc in route_docs.items():
                (tmp / "routes" / (rid + ".json")).write_text(
                    json.dumps(doc), encoding="utf-8")
            for eid, doc in event_docs.items():
                (tmp / "events" / (eid + ".json")).write_text(
                    json.dumps(doc), encoding="utf-8")
            # Every mutation sits inside the try: there is no
            # before-the-try window that can leave the module globals
            # dirty, and the finally below always restores them.
            # Warnings go to stderr, captured so warn= cases can pin them.
            try:
                globals()["ROUTES_DIR"] = tmp / "routes"
                globals()["EVENTS_DIR"] = tmp / "events"
                globals()["REGISTRY"] = tmp / "registry.json"
                globals()["LEVELS_DIR"] = tmp / "levels"
                buf = io.StringIO()
                with redirect_stderr(buf):
                    _, _, layout = compile_all(None)
                err = buf.getvalue()
            except ValueError as ex:
                if expect is None:
                    raise AssertionError(
                        "%s: unexpected failure: %s" % (label, ex))
                if expect not in str(ex):
                    raise AssertionError(
                        "%s: wrong failure: %r (want %r)"
                        % (label, str(ex), expect))
                results.append("%s: rejected (%s)" % (label, expect))
            else:
                if expect is not None:
                    raise AssertionError(
                        "%s: expected failure %r, compiled clean"
                        % (label, expect))
                if warn is not None and warn not in err:
                    raise AssertionError(
                        "%s: missing warning %r (stderr was %r)"
                        % (label, warn, err))
                results.append("%s: ok" % label)
                return layout
            finally:
                (globals()["ROUTES_DIR"],
                 globals()["EVENTS_DIR"],
                 globals()["REGISTRY"],
                 globals()["LEVELS_DIR"]) = saved
        return None

    fog_only = {"only_in": ["fog"]}
    rain_battle = battle("bt_rain", {"only_in": ["rain"]})
    # 1. Positive control: universal pool + battle surprise compile,
    # and the layout sidecar carries the pinned offsets.
    layout = attempt(
        "positive",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")})
    assert '"weather_stay": 56' in layout, layout
    assert '"foot": 0' in layout, layout
    # 2. Stale duration keys are rejected, not silently ignored.
    attempt(
        "stale-days_min",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR, days_min=1)})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="unknown key")
    # 3. Gated pool entry on a climateless road is dead content.
    attempt(
        "climateless-gated-pool",
        {"r_ok": route("r_ok", [{"event": "ev_fog", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}], {})},
        {"ev_fog": choice("ev_fog", fog_only),
         "bt_ok": battle("bt_ok")},
        expect="no climate")
    # 4. Allowed weather with no admissible pool event.
    attempt(
        "rain-without-admissible-pool",
        {"r_ok": route("r_ok", [{"event": "ev_fog", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"rain": {"weight": 100, "stay": 4,
                                          "decay": 1, "provisions": 1,
                                          "hunt": -10}})},
        {"ev_fog": choice("ev_fog", fog_only),
         "bt_ok": battle("bt_ok")},
        expect="no pool event stages in weather 'rain'")
    # 5. Surprise pool with no admissible battle.
    attempt(
        "surprise-without-admissible-battle",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "ev_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok")},
        expect="no surprise-pool battle stages in weather 'clear'")
    # 6. Gated surprise battle on a climateless road.
    attempt(
        "climateless-gated-surprise",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_rain", "weight": 3}], {})},
        {"ev_ok": choice("ev_ok"), "bt_rain": rain_battle},
        expect="no climate")
    # 7. Unknown weather in only_in is rejected, not silently ignored.
    attempt(
        "only_in-unknown-weather",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok", {"only_in": ["monsoon"]}),
         "bt_ok": battle("bt_ok")},
        expect="unknown weather")
    # 8. An empty only_in list is rejected (absent means any weather;
    # an explicit empty list would admit nothing, so it is a mistake).
    attempt(
        "only_in-empty-list",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok", {"only_in": []}),
         "bt_ok": battle("bt_ok")},
        expect="non-empty")
    # 9. A zero-weight pool entry is rejected by the validator.  The
    # admissibility check above also filters weight 0, so if the
    # validator ever relaxes, a pool whose only admissible event
    # weighs nothing still fails as "no pool event stages" instead
    # of summing to zero at runtime.
    attempt(
        "pool-weight-zero",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 0}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="weight must be 1..255")
    # 10. An event gated only to weathers the road never rolls warns
    # but still compiles: ev_ok covers clear, so the road is sound
    # and ev_rain is merely dead content.
    attempt(
        "dead-content-warns",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3},
                                {"event": "ev_rain", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok"),
         "ev_rain": choice("ev_rain", {"only_in": ["rain"]}),
         "bt_ok": battle("bt_ok")},
        warn="dead content")
    # 11. Camp index >= steps - 1 (last marker is arrival, not a camp).
    attempt(
        "camp-index-out-of-range",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)}, extra={"camps": [3]})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="camp index 3 out of range")
    # 12. marker_min below runtime TRAVEL_MARKER_FLOOR (3).
    attempt(
        "marker-min-below-floor",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)}, extra={"marker_min": 2})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="marker_min must be 3..30")
    # 13. steps > TRAVEL_DOT_MAX (16).
    r_17 = route("r_ok", [{"event": "ev_ok", "weight": 3}],
                 [{"event": "bt_ok", "weight": 3}], {"clear": dict(CLEAR)})
    r_17["methods"][0]["steps"] = 17
    attempt(
        "steps-above-dot-max",
        {"r_ok": r_17},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="steps must be 0..16")
    # 14. Morning-raid block missing.
    attempt(
        "raid-missing",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)}, extra={"raid": None})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="raid must be an object")
    # 15. Raid arena not in the registry.
    attempt(
        "raid-unknown-scene",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "NOWHERE",
                                     "x": 1, "y": 1}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="unknown raid scene")
    # 16. Raid spawn outside the arena bounds.
    attempt(
        "raid-spawn-out-of-bounds",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "ARENA",
                                     "x": 99, "y": 1}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="outside")
    # 17. Raid target without its own track.
    attempt(
        "raid-arena-without-track",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "SC2", "x": 0, "y": 0}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="has no MUSIC_* track")
    # 18. Raid spawn stacked on another object.
    attempt(
        "raid-spawn-occupied",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "ARENA",
                                     "x": 5, "y": 5}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="is occupied by")
    # 19. Raid arena outside the route's origin biome.
    attempt(
        "raid-wrong-biome",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"origin_biome": "village",
                              "raid": {"scene": "ARENA",
                                       "x": 2, "y": 2}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="is not origin biome")
    # 20. Raid arena with an unknown tileset (no silent empty-table
    # walkability).
    attempt(
        "raid-unknown-tileset",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "WEIRD",
                                     "x": 1, "y": 1}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="unknown tileset")
    # 21. Raid scene in the registry but with no level file.
    attempt(
        "raid-missing-level-file",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "GHOST",
                                     "x": 1, "y": 1}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="not found")
    # 22. Bool is not an integer coordinate.
    attempt(
        "raid-bool-coordinate",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                       [{"event": "bt_ok", "weight": 3}],
                       {"clear": dict(CLEAR)},
                       extra={"raid": {"scene": "ARENA",
                                     "x": True, "y": 1}})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok")},
        expect="must be an integer")
    print("journeys self-test: %d cases green" % len(results))
    for line in results:
        print("  %s" % line)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", required=False)
    ap.add_argument("-o", dest="out", default=None)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true",
                    help="run the compiler's own negative tests and exit")
    args = ap.parse_args()
    try:
        if args.self_test:
            return run_selftest()
        if not args.all:
            print("journey_compile: need --all (or --self-test)",
                  file=sys.stderr)
            return 2
        out = Path(args.out) if args.out else OUT_DEFAULT
        if args.check:
            fresh, fresh_hdr, fresh_layout = compile_all(None)
            want = out.read_text(encoding="utf-8")
            hdr_path = out.parent / OUT_IDS_NAME
            want_hdr = hdr_path.read_text(encoding="utf-8") if hdr_path.exists() else ""
            layout_path = out.parent / OUT_LAYOUT_NAME
            want_layout = layout_path.read_text(encoding="utf-8") if layout_path.exists() else ""
            if fresh != want or fresh_hdr != want_hdr or fresh_layout != want_layout:
                print("journeys-check: committed travel content is stale "
                      "(re-run journey_compile.py --all)", file=sys.stderr)
                return 1
            print("journeys-check: fresh")
            return 0
        compile_all(out)
        print("Compiled %s" % out)
        return 0
    except ValueError as ex:
        print("journey_compile: %s" % ex, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
