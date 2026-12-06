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
            or compilation fails.  Convention (warning, not error):
            one choice should not mix micro-step delay/save costs
            with a full-day burn unless the fiction earns it; when in
            doubt, price in daylight.
    ambient: text (<=20 flavor line, [A]-dismissed, no options, no
            risk rolls, no costs, no rewards).  Pinned once per leg by
            the runtime (never pooled, never staged directly);
            optional acts + only_in gate it exactly like other events.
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

OUT_DEFAULT = REPO_ROOT / "src" / "game" / "travel_content.c"
OUT_IDS_NAME = "travel_routes_generated.h"
OUT_LAYOUT_NAME = "travel_layout.json"
OUT_AMBIENT_NAME = "travel_ambient_content.c"

TRAVEL_POOL_MAX = 64
TRAVEL_SURPRISE_MAX = 32
TRAVEL_TEXT_LEN = 20
TRAVEL_NAME_LEN = 11
TRAVEL_OPT_LEN = 8
TRAVEL_METHODS_MAX = 2
TRAVEL_BANK = 14
# Ambient flavor lines (docs/new-travel-experiment.md §7) live in a
# compact bank-17 table (bank 14 is at the brim): the runtime pins one
# per leg without replacement.  16 entries max (WRAM seen bitmask).
AMBIENT_BANK = 17
AMBIENT_MAX = 16

# Canonical struct layout mirror (must match src/game/travel.h byte
# for byte: SDCC packs these tables with no padding, verified against
# the linked ROM).  Single source of truth for two artifacts:
#  - build-time typedef-array-size pins emitted into travel_content.c
#    (a travel.h drift fails the compile loudly, never silently), and
#  - test-time offsets in travel_layout.json, so the verifier never
#    hardcodes s_route addresses.
# NOTE: the pin values below are hand-mirrored from travel.h field
# order.  The pins catch drift, but adding/removing/reordering a
# field (or changing TRAVEL_METHODS_MAX, which sizes TravelRoute via
# 85 + TRAVEL_METHODS_MAX * 210) still needs this table updated too.
# A cleaner future is to parse the offsets out of a compiled
# sizeof/offsetof dump instead of mirroring them here.
# (struct, field) -> byte offset; SIZEOF -> struct byte size.
LAYOUT_FIELDS = [
    ("TravelRoute", "name", 0),
    ("TravelRoute", "dest_scene", 21),
    ("TravelRoute", "act", 22),
    ("TravelRoute", "dest_x", 23),
    ("TravelRoute", "dest_y", 24),
    ("TravelRoute", "provisions_price", 25),
    ("TravelRoute", "provisions_per_day", 26),
    ("TravelRoute", "hunt_prov_min", 27),
    ("TravelRoute", "hunt_prov_max", 28),
    ("TravelRoute", "hunt_jackpot_min", 29),
    ("TravelRoute", "hunt_jackpot_max", 30),
    ("TravelRoute", "hunt_jackpot_chance", 31),
    ("TravelRoute", "starve_prov_hp", 32),
    ("TravelRoute", "starve_prov_every", 33),
    ("TravelRoute", "hunt_delay_min", 34),
    ("TravelRoute", "hunt_delay_max", 35),
    ("TravelRoute", "rest_heal", 36),
    ("TravelRoute", "rest_delay", 37),
    ("TravelRoute", "study_save_min", 38),
    ("TravelRoute", "study_save_max", 39),
    ("TravelRoute", "study_lost_min", 40),
    ("TravelRoute", "study_lost_max", 41),
    ("TravelRoute", "study_prov", 42),
    ("TravelRoute", "weather_weight", 43),
    ("TravelRoute", "weather_stay", 51),
    ("TravelRoute", "weather_decay", 59),
    ("TravelRoute", "weather_prov", 67),
    ("TravelRoute", "weather_hunt", 75),
    ("TravelRoute", "weather_max_shifts", 83),
    ("TravelRoute", "method_count", 84),
    ("TravelRoute", "gear_tier", 85),
    ("TravelRoute", "methods", 86),
    ("TravelMethod", "name", 0),
    ("TravelMethod", "cost_gold", 12),
    ("TravelMethod", "steps", 14),
    ("TravelMethod", "frequency", 15),
    ("TravelMethod", "pool_count", 16),
    ("TravelMethod", "pool_event", 17),
    ("TravelMethod", "pool_weight", 81),
    ("TravelMethod", "surprise_count", 145),
    ("TravelMethod", "surprise_event", 146),
    ("TravelMethod", "surprise_weight", 178),
    ("TravelEvent", "kind", 0),
    ("TravelEvent", "battle", 1),
    ("TravelEvent", "enemy_name", 2),
    ("TravelEvent", "enemy_hp", 14),
    ("TravelEvent", "victory_gold", 15),
    ("TravelEvent", "victory_days", 17),
    ("TravelEvent", "victory_provisions", 18),
    ("TravelEvent", "late_hp", 19),
    ("TravelEvent", "text", 20),
    ("TravelEvent", "weather_mask", 41),
    ("TravelEvent", "opt_label", 42),
    ("TravelEvent", "opt_risk", 60),
    ("TravelEvent", "opt_ok", 62),
]
LAYOUT_SIZES = [
    ("TravelRoute", 86 + TRAVEL_METHODS_MAX * 210),
    ("TravelMethod", 210),
    ("TravelEvent", 122),
    ("TravelOutcome", 30),
    ("TravelWxMod", 8),
]

# Fixed weather vocabulary (ids match travel.h TRAVEL_WEATHER_*).
WEATHER_NAMES = ["clear", "rain", "storm", "heat",
                 "cold", "wind", "snow", "fog"]
WEATHER_ID = {n: i for i, n in enumerate(WEATHER_NAMES)}

# Journey scenery biomes.  Each route declares origin_biome/destination_biome
# from this set; the travel art pipeline fetches assets/travels/<biome>.png
# for each side (see assets/travel-screen.tiles.json "scenery").
TRAVEL_BIOMES = {"forest", "village", "desolate", "snow"}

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
        elif kind == "ambient":
            check_text("text", doc.get("text"), eid)
            for key in doc.keys():
                if key not in ("id", "kind", "text", "acts", "only_in"):
                    fail("%s: ambient events carry only text (+ optional "
                         "acts/only_in), got '%s'" % (eid, key))
            events.append({"id": eid, "kind": "ambient",
                           "text": doc["text"],
                           "acts": check_acts(doc, eid),
                           "weather_mask": check_weather_list(doc, eid)})
        else:
            fail("%s: kind must be 'battle', 'choice', 'ambient' or 'ruins'" % eid)
    if not events:
        fail("no events in journeys/events/")
    if len(events) >= 255:
        fail("too many events (%d, max 254: 255 is TRAVEL_EVENT_NONE)"
             % len(events))
    return events


def load_routes(scenes, event_ids, event_acts, event_masks, event_kinds):
    routes = []
    seen = set()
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
            for key, lo, hi in (("steps", 0, 255), ("frequency", 0, 255),
                                 ("surprise_frequency", 0, 255)):
                v = m.get(key)
                if not isinstance(v, int) or not (lo <= v <= hi):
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
                    if event_kinds[entry["event"]] == "ambient":
                        fail("%s/%s: ambient event '%s' in %s is pinned "
                             "once per leg by the runtime, never pooled"
                             % (rid, mid, entry["event"], label))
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


def emit(routes, events, scenes, battle_ids):
    event_index = {e["id"]: i for i, e in enumerate(events)}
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
            lines.append("                %d, /* frequency (surprise rolls) */"
                         % m["surprise_frequency"])
            lines.append("                %d, /* pool_count (markers) */" % len(pool))
            lines.append("                { %s }, /* pool_event */" % ev)
            lines.append("                { %s }, /* pool_weight */" % wt)
            lines.append("                %d, /* surprise_count */"
                         % len(surprise))
            lines.append("                { %s }, /* surprise_event */" % sev)
            lines.append("                { %s }, /* surprise_weight */" % swt)
            lines.append("            },")
        for _ in range(TRAVEL_METHODS_MAX - len(doc["methods"])):
            lines.append('            { "", 0, 0, 0, 0, { 0 }, { 0 }, 0, { 0 }, { 0 } },')
        lines.append("        },")
        lines.append("    },")
    lines.append("};")
    lines.append("")
    lines.append("const uint8_t g_travel_route_count = %d;" % len(routes))
    lines.append("")
    lines.append("const TravelEvent g_travel_events[] = {")
    for e in events:
        if e["kind"] == "ambient":
            # Ambient flavor lines live in the compact bank-17 table
            # (emit_ambient below), never in the bank-14 event tables.
            continue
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
    # Bank-14 applicator body (same bank as the tables above): bakes
    # the active weather's deltas into the staged event copy.  Keeps
    # the fixed bank clear (AGENTS.md 52.18): WRAM + same-bank reads
    # only, no fixed-bank calls, no di/ei.  Pointers select the
    # option's fields once, so one clamp ladder serves both options.
    return """
/* Weather-interaction applicator (this bank, next to its tables). */
static int8_t wx_clamp(int16_t v, int16_t lo, int16_t hi)
{
    if (v < lo) return (int8_t)lo;
    if (v > hi) return (int8_t)hi;
    return (int8_t)v;
}

static void wx_apply_outcome(TravelOutcome *o, const TravelWxMod *m)
{
    o->hurt = wx_clamp((int16_t)(o->hurt + m->hurt), 0, 30);
    if (o->battle == 0xFF) {
        o->delay = wx_clamp((int16_t)(o->delay + m->delay), 0, 10);
        o->save = wx_clamp((int16_t)(o->save + m->save), 0, 10);
        o->days = wx_clamp((int16_t)(o->days + m->days), 0, 10);
        o->prov = wx_clamp((int16_t)(o->prov + m->prov), -30, 30);
    }
}

void travel_wx_apply_banked(void)
{
    uint8_t i;
    const TravelWxMod *m;
    int16_t gear;
    uint8_t ltier;
    uint8_t ldur;
    uint8_t llit;
    if (g_travel_weather == TRAVEL_WEATHER_NONE) return;
    if (s_event.kind != TRAVEL_EVENT_CHOICE) return;
    /* Lit-lantern latch for the fog check below (legacy tier-0 bits
     * guide on ownership alone; tiered lanterns need durability).
     * Packing lives once in travel.h (macros); this template only
     * binds it to the staged row. */
    gear = g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
    ltier = TRAVEL_LANTERN_TIEROF(gear);
    ldur = 0;
    if (gear >= 0) {
        ldur = TRAVEL_GEAR_DUROF(gear);
    }
    /* Shared bank-11 active rule: legacy tier-0 bits guide on
     * ownership alone, tiered lanterns need durability. */
    llit = (uint8_t)((ltier == 0) ? (((uint8_t)gear & TRAVEL_GEAR_LANTERN) != 0)
                                  : (ldur > 0));
    for (i = 0; i < g_travel_wxmod_count; i++) {
        m = &g_travel_wxmods[i];
        if (m->event != g_travel_event) continue;
        if (m->weather != g_travel_weather) continue;
        /* Lantern: fog stops twisting navigation (its delay/save
         * extras fall away; mixed mods still apply in full, so a future
         * fog mod carrying hurt/prov/days is never silently dropped). */
        if (m->weather == TRAVEL_WEATHER_FOG &&
            llit &&
            (m->delay != 0 || m->save != 0) &&
            m->hurt == 0 && m->days == 0 && m->prov == 0) continue;
        if (m->option == 0) {
            wx_apply_outcome(&s_event.opt_ok[0], m);
            wx_apply_outcome(&s_event_fail.opt[0], m);
        } else if (m->option == 1) {
            wx_apply_outcome(&s_event.opt_ok[1], m);
            wx_apply_outcome(&s_event_fail.opt[1], m);
        }
    }
}

/* Weather-gated pickers (this bank): the open-road marker-pool pick
 * and the starving-party surprise-pool ambush pick.  Both read the
 * WRAM staged route copy (s_route, always mapped and always in sync
 * with the running journey), so host-side tests can shrink pools to
 * single events.  Bodies stay tiny on purpose (AGENTS.md 52.19:
 * SDCC miscompiles are layout-sensitive: one loop per helper, no
 * calls and no variable shifts inside loops).  Each entry resolves
 * the live weather to a bit test ONCE (wbit/strict below); every
 * loop then uses only byte compares and ANDs, which always compile
 * cleanly.  Climateless roads (NONE) admit only ungated 0xFF events.
 * Pool pick in: g_bk_byte_a = method, g_bk_byte_b = rng.
 * Starve pick in: g_bk_byte_a = method, g_bk_byte_b = rng.
 * Out (both): g_bk_byte_a = event index or TRAVEL_EVENT_NONE. */

/* Resolve the live weather to a loop-safe test: strict (climateless
 * roads admit only ungated events) or a single bit to AND against
 * each mask.  Called once per dispatch, never inside a loop.
 * Corrupt weather (>= COUNT, never rolled by the climate) is treated
 * like NONE: only ungated events stage, so a gated event can never
 * slip through on an invalid condition. */
static void travel_wx_mode(uint8_t *wbit, uint8_t *strict)
{
    if (g_travel_weather == TRAVEL_WEATHER_NONE) {
        *wbit = 0;
        *strict = 1;
    } else if (g_travel_weather >= TRAVEL_WEATHER_COUNT) {
        *wbit = 0;
        *strict = 1;
    } else {
        *wbit = (uint8_t)(1 << g_travel_weather);
        *strict = 0;
    }
}

/* Masked rejection resample without % or / (AGENTS.md 52.18). */
static uint8_t travel_resample(uint8_t pick, uint8_t count)
{
    uint8_t mask;
    if (count <= 1) return 0;
    mask = 1;
    while (mask < (uint8_t)(count - 1)) {
        mask = (uint8_t)((mask << 1) | 1);
    }
    pick = (uint8_t)(pick & mask);
    if (pick >= count) {
        if (!g_travel_rng) {
            g_travel_rng = 0xACE1;
        }
        while (pick >= count) {
            g_travel_rng ^= (uint16_t)(g_travel_rng << 7);
            g_travel_rng ^= (uint16_t)(g_travel_rng >> 9);
            g_travel_rng ^= (uint16_t)(g_travel_rng << 8);
            pick = (uint8_t)((uint8_t)g_travel_rng & mask);
        }
    }
    return pick;
}

/* Admissible marker-pool weight sum for one method. */
static uint8_t travel_pool_sum(uint8_t method, uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t sum;
    uint8_t wmask;
    const TravelMethod *m;
    if (method >= s_route.method_count) return 0;
    m = &s_route.methods[method];
    sum = 0;
    for (i = 0; i < m->pool_count; i++) {
        ev = m->pool_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind == TRAVEL_EVENT_RUINS) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        sum = (uint8_t)(sum + m->pool_weight[i]);
    }
    return sum;
}

/* k-th admissible marker-pool event by weight (r < sum). */
static void travel_pool_select(uint8_t method, uint8_t r,
                               uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t cum;
    uint8_t wmask;
    const TravelMethod *m;
    m = &s_route.methods[method];
    cum = 0;
    for (i = 0; i < m->pool_count; i++) {
        ev = m->pool_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind == TRAVEL_EVENT_RUINS) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        cum = (uint8_t)(cum + m->pool_weight[i]);
        if (r < cum) {
            g_bk_byte_a = ev;
            return;
        }
    }
}

void travel_pool_pick_banked(void)
{
    uint8_t method;
    uint8_t sum;
    uint8_t wbit;
    uint8_t strict;
    method = g_bk_byte_a;
    g_bk_byte_a = TRAVEL_EVENT_NONE;
    travel_wx_mode(&wbit, &strict);
    sum = travel_pool_sum(method, wbit, strict);
    if (sum == 0) return;
    travel_pool_select(method, travel_resample(g_bk_byte_b, sum),
                       wbit, strict);
}

/* Admissible surprise-pool battle count for one method. */
static uint8_t travel_surprise_count(uint8_t method,
                                     uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t count;
    uint8_t wmask;
    const TravelMethod *m;
    if (method >= s_route.method_count) return 0;
    m = &s_route.methods[method];
    count = 0;
    for (i = 0; i < m->surprise_count; i++) {
        ev = m->surprise_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind != TRAVEL_EVENT_BATTLE) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        count++;
    }
    return count;
}

/* k-th admissible surprise-pool battle. */
static void travel_surprise_select(uint8_t method, uint8_t pick,
                                   uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t wmask;
    const TravelMethod *m;
    m = &s_route.methods[method];
    for (i = 0; i < m->surprise_count; i++) {
        ev = m->surprise_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind != TRAVEL_EVENT_BATTLE) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        if (pick == 0) {
            g_bk_byte_a = ev;
            return;
        }
        pick--;
    }
}

void travel_starve_battle_banked(void)
{
    uint8_t method;
    uint8_t count;
    uint8_t wbit;
    uint8_t strict;
    method = g_bk_byte_a;
    g_bk_byte_a = TRAVEL_EVENT_NONE;
    travel_wx_mode(&wbit, &strict);
    count = travel_surprise_count(method, wbit, strict);
    if (count == 0) return;
    travel_surprise_select(method, travel_resample(g_bk_byte_b, count),
                           wbit, strict);
}
"""


def emit_fail_body(events, event_index):
    lines = []
    lines.append("/* Fail branches: same order as g_travel_events. */")
    lines.append("const TravelEventFail g_travel_event_fails[] = {")
    for e in events:
        if e["kind"] == "ambient":
            # No fail row: ambients are not in g_travel_events, so the
            # parallel fail table must skip them to keep indices aligned.
            continue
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


def emit_layout(routes):
    """Test-readable struct offsets (travel_layout.json): the verifier
    derives every s_route address from this instead of hardcoding
    them, so a layout change cannot silently desync the tests (and
    the typedef-array-size pins above fail the compile first anyway)."""
    fields = {}
    for struct, field, off in LAYOUT_FIELDS:
        fields.setdefault(struct, {})[field] = off
    sizes = dict(LAYOUT_SIZES)
    methods = {}
    for doc in routes:
        methods[doc["id"]] = {m["id"]: i for i, m in enumerate(doc["methods"])}
    return json.dumps({"fields": fields, "sizes": sizes,
                       "methods": methods,
                       "route_order": [doc["id"] for doc in routes]},
                      indent=2) + "\n"


def check_signpost_fare():
    # The signpost picker hardcodes the carriage fare (bank 11 has no
    # room to read the route table for a label): every instant paid
    # method in every route must agree with SIGNPOST_CARRIAGE_COST, or
    # the picker advertises a fare the gate doesn't charge.
    nav = REPO_ROOT / "src" / "game" / "signpost_nav_banked.c"
    m = re.search(r"#define SIGNPOST_CARRIAGE_COST (\d+)",
                  nav.read_text(encoding="utf-8"))
    if not m:
        fail("signpost_nav_banked.c: SIGNPOST_CARRIAGE_COST macro not found")
    macro = int(m.group(1))
    fares = set()
    for path in sorted(ROUTES_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for meth in doc.get("methods", []):
            if meth.get("steps", -1) == 0 and meth.get("cost_gold", 0) > 0:
                fares.add(meth["cost_gold"])
    if not fares:
        return  # foot-only fixture sets (self-test) carry no fare
    if len(fares) != 1:
        fail("carriage fares disagree across routes: %s" % sorted(fares))
    if macro != next(iter(fares)):
        fail("SIGNPOST_CARRIAGE_COST %d != route carriage fare %d"
             % (macro, next(iter(fares))))


def warn_daylight_mixing(events):
    """Convention (docs/new-travel-experiment.md §6, warning not error):
    one choice should not mix micro-step delay/save costs with a
    full-day burn unless the fiction earns it.  When in doubt, price
    in daylight."""
    for e in events:
        if e["kind"] != "choice":
            continue
        doc = e["doc"]
        for opt in ("opt1", "opt2"):
            for branch_name, branch in (
                    (opt + "_effects", doc[opt + "_effects"]),
                    (opt + "_effects.fail",
                     doc[opt + "_effects"]["fail"])):
                if branch.get("battle") is not None:
                    continue
                if branch.get("days", 0) != 0 and (
                        branch.get("delay", 0) != 0 or
                        branch.get("save", 0) != 0):
                    print("journey_compile: warning: %s: %s mixes "
                          "micro-step delay/save with a full-day burn "
                          "(price in daylight unless the fiction earns it)"
                          % (e["id"], branch_name), file=sys.stderr)


def emit_ambient(ambients):
    """Compact ambient flavor table (bank 17, not bank 14): one pinned
    beat per leg, read directly by the bank-17 dawn/pin bodies (same
    bank, no banked_copy).  16 entries max (WRAM seen bitmask)."""
    lines = []
    lines.append("/**")
    lines.append(" * Generated by journey_compile.py.")
    lines.append(" * Do not edit directly -- edit the journeys JSON and re-run.")
    lines.append(" * Linked into the travel-demo ROM only (TRAVEL_SRCS).")
    lines.append(" */")
    lines.append("")
    lines.append('#include "travel.h"')
    lines.append("")
    lines.append("#pragma bank %d" % AMBIENT_BANK)
    lines.append("")
    lines.append("const TravelAmbient g_travel_ambients[] = {")
    for e in ambients:
        bits = 0
        for a in e["acts"]:
            bits |= (1 << (a - 1))
        lines.append("    { /* %s */" % e["id"])
        lines.append("        %s, /* text */" % c_str(e["text"]))
        lines.append("        %d, /* weather_mask */" % e["weather_mask"])
        lines.append("        %d, /* act_mask (bit a-1 per admitted act) */"
                     % bits)
        lines.append("    },")
    if not ambients:
        lines.append('    { "", 0xFF, 0x1FF },')
    lines.append("};")
    lines.append("")
    lines.append("const uint8_t g_travel_ambient_count = %d;" % len(ambients))
    lines.append("")
    return "\n".join(lines)


def compile_all(out_path):
    battle_ids = load_battle_ids()
    scenes = load_registry()
    events_all = load_events(battle_ids)
    ambients = [e for e in events_all if e["kind"] == "ambient"]
    events = [e for e in events_all if e["kind"] != "ambient"]
    if len(ambients) > AMBIENT_MAX:
        fail("too many ambient events (%d, max %d: WRAM seen bitmask)"
             % (len(ambients), AMBIENT_MAX))
    by_id = {e["id"]: e for e in events_all}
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
    routes = load_routes(scenes, {e["id"] for e in events_all},
                         {e["id"]: e["acts"] for e in events_all},
                         {e["id"]: e["weather_mask"] for e in events_all},
                         {e["id"]: e["kind"] for e in events_all})
    warn_daylight_mixing(events)
    check_signpost_fare()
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
    layout = emit_layout(routes)
    ambient_text = emit_ambient(ambients)
    if out_path is not None:
        out_path.write_text(text, encoding="utf-8")
        (out_path.parent / OUT_IDS_NAME).write_text(hdr, encoding="utf-8")
        (out_path.parent / OUT_LAYOUT_NAME).write_text(layout, encoding="utf-8")
        (out_path.parent / OUT_AMBIENT_NAME).write_text(ambient_text,
                                                       encoding="utf-8")
    return text, hdr, layout, ambient_text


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

    def route(rid, pool, surprise, weather, max_shifts=1):
        return {"id": rid, "name": "TEST ROAD",
                "start": "SC1", "destination": "SC2",
                "origin_biome": "forest", "destination_biome": "village",
                "dest_x": 0, "dest_y": 0,
                "supply": {"provisions_price": 2, "provisions_per_day": 2,
                           "gear_tier": 1},
                "camp": CAMP, "weather": weather,
                "weather_max_shifts": max_shifts,
                "methods": [{"id": "foot", "name": "WALK",
                             "cost_gold": 0, "steps": 4,
                             "frequency": 8, "pool": pool,
                             "surprise_pool": surprise,
                             "surprise_frequency": 8 if surprise else 0}],
                "act": 2}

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
                json.dumps({"scenes": {"SC1": 0, "SC2": 1}}),
                encoding="utf-8")
            for sid in ("SC1", "SC2"):
                (tmp / "levels" / ("%s.json" % sid.lower())).write_text(
                    json.dumps({"id": sid,
                                "map": {"width": 20, "height": 18}}),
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
                    _, _, layout, _ = compile_all(None)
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
    assert '"weather_stay": 51' in layout, layout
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
    def ambient(eid, extra=None):
        doc = {"id": eid, "kind": "ambient", "text": "QUIET TRAIL."}
        if extra:
            doc.update(extra)
        return doc

    # 11. Ambient flavor lines compile into the bank-17 table (not the
    # bank-14 event tables) and never need a pool slot.
    layout = attempt(
        "ambient-ok",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok"),
         "amb_ok": ambient("amb_ok")})
    # 12. Ambient events are pinned once per leg, never pooled.
    attempt(
        "ambient-in-pool",
        {"r_ok": route("r_ok", [{"event": "amb_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok"),
         "amb_ok": ambient("amb_ok")},
        expect="never pooled")
    # 13. Ambient events carrying choice/battle/ruins keys are rejected.
    attempt(
        "ambient-with-effects",
        {"r_ok": route("r_ok", [{"event": "ev_ok", "weight": 3}],
                               [{"event": "bt_ok", "weight": 3}],
                               {"clear": dict(CLEAR)})},
        {"ev_ok": choice("ev_ok"), "bt_ok": battle("bt_ok"),
         "amb_ok": ambient("amb_ok", {"gold": 5})},
        expect="only text")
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
            fresh, fresh_hdr, fresh_layout, fresh_ambient = compile_all(None)
            want = out.read_text(encoding="utf-8")
            hdr_path = out.parent / OUT_IDS_NAME
            want_hdr = hdr_path.read_text(encoding="utf-8") if hdr_path.exists() else ""
            layout_path = out.parent / OUT_LAYOUT_NAME
            want_layout = layout_path.read_text(encoding="utf-8") if layout_path.exists() else ""
            ambient_path = out.parent / OUT_AMBIENT_NAME
            want_ambient = ambient_path.read_text(encoding="utf-8") if ambient_path.exists() else ""
            if fresh != want or fresh_hdr != want_hdr or fresh_layout != want_layout or fresh_ambient != want_ambient:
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
