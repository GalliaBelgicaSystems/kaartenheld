"""Headless verification driver for the travel-demo ROM.

Usage: python3 tools/verify_travel_demo.py [MODE] (from repo root,
inside `nix develop` for PyBoy)
  premium: carriage instant travel (-250G, no days, no events)
  nogold:  refused carriage (NEED GOLD! on the board, gold/days kept)
  supply:  field merchant tips dialogue + board provisions + leave
  gear:    per-road fixed tiers (field 1, town 2, desolate 3),
           replace-on-buy, FIX/MAX rows, NEED GOLD! paths,
           tier+durability vars, HERO tab material names + durability,
           tiered boot shave (cloth 8->7, rubber 8->6, leather 8->5)
  broke:   0%-worn kit is removed outright; the arrival popup names
           every broken slot; the next board re-sells the tier
  hero:    HERO gear rows for every tier name, unowned rows, sub-100
           padding, spent slots, staged-garbage clamps (direct staging;
           buy flows live in gear)
  wear:    per-day durability loss, breakage at 0% (removed +
           arrival popup), FIX re-buy restores, candle blows out in
           rain, oil never does
  repair:  FIX pricing (half at/above half durability, full below)
  fog:     lit lantern cancels the fog navigation extra (+2 steps),
           spent/unlit camps eat the full +4
  limits:  NEED GOLD on a broke purse, qty clamps 1..affordable,
           FULL at 99 stock without charging, zeroed entry attrs
  forecast: 3 peeked days vs 3 burned days (camp sleeps),
           proving sleeps can't reshuffle the weather
  board:   voyage-board forecast continuity (chapter-1 road): the
           previewed NEXT weathers, NEED and first-day BURN match
           the first burned days exactly (same stream); boots no
           longer shave the DAYS count
  starve:  dry road stages a starving ambush; two dry sleeps faint
           (never a game over); fed marches decline shares freely
           with no battles.
  ambush:  foot pool forced at runtime to [ambush_slimes] @100%
  help:    foot pool forced at runtime to [traveler_help] @100%
  ignore:  same tuning; ignore keeps the schedule
  defeat:  lose on purpose: captured by kobolds (never a game over
            on the road -- full HP, all cards, wake in the camp)
  unprepared: walking with 0 provisions starts immediately into the
            day-1 morning menu (HUNT/STUDY/RAID/CONTINUE); CONTINUE
            starts marching
  robbed_dup: duplicate-heavy deck, forced robbed roll: exactly 3
            distinct cards leave
  faint:   all four faint outcomes via forced rolls (safe/robbed arrive,
            origin returns, capture escapes south to the field)
  flee:    fleeing is impossible on the road (B back-out bloups,
           the ambush continues; win it to resume the journey)
  days:    ticks burn no days; sleeps burn 1 (snow 2); victories
           burn their days; zero crossing flips the Lord, late
           ambushes buff
  wxshift: stay=5 holds, decayed-to-zero leaves exactly once, the
           single-shift latch blocks a second change, and 300
           seeded days at 3/5 land near 3/5.
  wxgate:  weather-gated pool filter: CLEAR stages only
           wild_berries, FOG stages only strange_fog.
  wxempty: empty admissible pool (fog-gated pool under latched
           RAIN) stages nothing and the march resumes.
  events:  foot pools forced at runtime to single events:
           SHARE path on the act-1 road, slime-pack FIGHT on act 2.
  tick:    clock cadence (auto 16f/tick, B identical cost):
           marching burns ticks and marker distance, never days
           or provisions.
  camp:    marker camp menu (shipped tuning): the camp holds the
           march (no auto-advance), SLEEP/HUNT/STUDY/CONTINUE rows
           (+ PROV at trading posts), sleeps heal full and burn
           1 day at today's rate, dawn resets the clock and rolls
           the next marker.
  rough:   nightfall choice (PRESS ON / MAKE CAMP): MAKE CAMP sleeps
           rough (half heal rounded down, day burns, remaining marker
           ticks carry over); unlit camps roll the 1/5 night ambush
           (seeded) and post-victory dawns cleanly.
  acts:    per-road per-act tables (shipped tuning): chapter 1
           walks the 2-step act-1 road, the town signpost walks
           the 2-step road to the desolate field, whose signpost
           loops back to the field (4 steps); chapter 2 walks the
           10-step act-2 road.
  ruins:   roadside offer (shipped tuning, retries): EXPLORE enters
           the Eagle dungeon with no day burn; the south exit
           resumes the journey with no extra day; trip arrives.
  ruins_ignore: same tuning; IGNORE keeps the schedule, no day burn.
  full:    shipped tuning (rare surprise pool + 3-6 marker dots);
           asserts arrival only.
  loop:    honest-economy full loop (no pokes): fresh hero walks
           field -> town -> desolate -> field, stocking up on each
           signpost board and hunting/resting on the road; arrival
           alive proves the tuned economy funds the loop.

Drives: field boot -> signpost -> VOYAGE board -> journey -> steps/events -> village.
Battle wins use the walkthrough's poke-99 technique (test cheat, same
as transit_fight in tools/walkthrough/walks.py).
"""
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.join("tools", "walkthrough"))
from pyboy import PyBoy
from state_reader import (StateReader, ATTACK_TYPES, BATTLE_HAND, CARD_SIZE,
                          CARD_TYPE, CARD_VALUE, OFF_FLAGS, OFF_VARIABLES,
                          OFF_CURRENCY, OFF_PARTY, CHARACTER_STATE_HP,
                          OFF_CARDS_DECK, flag_bit)

ROM = "build/kaartenheld-travel-demo.gb"
SCREEN_OVERWORLD = 0
SCREEN_DIALOGUE = 1
SCREEN_BATTLE = 2
SCREEN_ENDING = 7
SCREEN_JOURNEY = 16
SCREEN_ITEM = 6
SCENE_ACT2_FIELD = 24
SCENE_ACT2_PORT_TOWN = 55
SCENE_ACT2_PORT_TOWN_WEST = 57
SCENE_ACT2_PORT_TOWN_GATE = 58
SCENE_ACT2_PORT_TOWN_DOCKS = 59
SCENE_DUNGEON_EAGLE_ROOM_1 = 32
SCENE_VILLAGE_AREA = 17

STORY_FLAG_SMUGGLER_ACCEPTED = 31
STORY_FLAG_KOBOLD_LIQUOR = 32
STORY_FLAG_SMUGGLER_RESCUED = 33
STORY_FLAG_SMUGGLER_DONE = 34
WORLD_TILESET_DESOLATE = 14


def _scene_id(name):
    """Scene numeric id from levels/registry.json (never hard-code ids:
    the registry is the single source of truth)."""
    reg = json.load(open("levels/registry.json", encoding="utf-8"))
    return reg["scenes"][name]


def _music_id(name):
    """MUSIC_* numeric id from src/audio/audio.h.  Parses the
    MusicTrack enum properly: strips // and /* */ comments, honors
    explicit = N values, counts the rest sequentially from 0."""
    text = open("src/audio/audio.h", encoding="utf-8").read()
    m = re.search(r"typedef enum \{(.*?)\} MusicTrack;", text, re.S)
    assert m, "MusicTrack enum not found in audio.h"
    body = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
    ids = {}
    next_val = 0
    for chunk in body.split(","):
        chunk = re.sub(r"//.*", "", chunk).strip()
        mm = re.match(r"\b(MUSIC_[A-Z0-9_]+)\b\s*(?:=\s*(\d+))?$", chunk)
        if not mm:
            continue
        if mm.group(2) is not None:
            next_val = int(mm.group(2))
        ids[mm.group(1)] = next_val
        next_val += 1
    assert name in ids, name
    return ids[name]


def _travel_const(name):
    """Integer #define from src/game/travel.h (never hard-code)."""
    text = open("src/game/travel.h", encoding="utf-8").read()
    m = re.search(r"#define\s+%s\s+(\d+)" % name, text)
    assert m, name
    return int(m.group(1))


SCENE_ARENA_MEADOW = _scene_id("arena_meadow")
SCENE_ARENA_RUINS = _scene_id("arena_ruins")
MUSIC_OVERWORLD = _music_id("MUSIC_OVERWORLD")
# Detour flag (g_travel_in_ruins, src/game/travel.h): raid arena.
TRAVEL_DETOUR_RAID = _travel_const("TRAVEL_DETOUR_RAID")
SCENE_ACT2_SWAMP = _scene_id("act2_swamp")
SCENE_ACT2_KOBOLD_CAMP = 31
# Named game variable ids (mirror src/game/game_ids.h: 1-based slots).
VARIABLE_ID_PROVISIONS = 12


class D:
    def __init__(self):
        self.pb = PyBoy(ROM, window="null")
        for _ in range(180):
            self.pb.tick()
        self.r = StateReader(self.pb, ROM)

    def tick(self, n=1):
        for _ in range(n):
            self.pb.tick()

    BTN_BIT = {"right": 0x01, "left": 0x02, "up": 0x04, "down": 0x08,
               "a": 0x10, "b": 0x20, "select": 0x40, "start": 0x80}

    def press(self, btn, settle=12):
        # PyBoy delivers physical button state several ticks late, so a
        # fixed 4-tick hold is a race (the press can release before the
        # game ever samples it).  Hold until the game's own pad byte
        # shows the bit (cap breaks a frozen-game deadlock), keep
        # holding a few more ticks so the edge iteration definitely
        # lands, then release AND WAIT FOR THE RELEASE TO BE SAMPLED
        # (pad bit clears).  Without the release ack, a stall-eaten
        # release leaves g_inp_prev set, which silently swallows every
        # later press of the same button (no 0->1 edge can ever form).
        # Held-then-acked is edge-safe: gameplay uses input_pressed.
        bit = self.BTN_BIT[btn]
        pad = self.r.sym.wram("g_inp_pad")
        self.pb.button_press(btn)
        for _ in range(40):
            self.tick(1)
            if self.pb.memory[pad] & bit:
                break
        self.tick(4)
        self.pb.button_release(btn)
        for _ in range(40):
            self.tick(1)
            if not (self.pb.memory[pad] & bit):
                break
        self.tick(settle)

    def screen(self):
        return self.pb.memory[self.r.g_game]

    def scene(self):
        return self.r.scene_state()

    def gold(self):
        return self.r.gold()

    def day(self):
        return self.r.variable(10)

    def trip_days(self):
        """Trip day tally (counts up all trip; settles against the
        global Convergence countdown once, at arrival)."""
        return tbyte(self, "g_travel_trip_days")

    def total_steps(self):
        return self.pb.memory[self.r.sym.wram("g_travel_total")]

    def prov(self):
        return self.r.variable(12)

    def weather(self):
        return self.pb.memory[self.r.sym.wram("g_travel_weather")]

    def poke_day(self, v):
        import struct
        addr = self.r.state + OFF_VARIABLES + 2 * (10 - 1)
        raw = struct.pack("<h", v)
        self.pb.memory[addr] = raw[0]
        self.pb.memory[addr + 1] = raw[1]
        self.tick(2)

    def poke_php(self, v):
        addr = self.r.state + OFF_PARTY + CHARACTER_STATE_HP
        self.pb.memory[addr] = v
        self.tick(2)

    def poke_gold(self, v):
        import struct
        addr = self.r.state + OFF_CURRENCY
        raw = struct.pack("<h", v)
        self.pb.memory[addr] = raw[0]
        self.pb.memory[addr + 1] = raw[1]
        self.tick(2)

    def rows(self):
        try:
            self.pb.memory[0xFF4F] = 0
        except Exception:
            pass
        scx = self.pb.memory[0xFF43]
        scy = self.pb.memory[0xFF42]
        out = []
        for r in range(18):
            line = ""
            for c in range(20):
                t = self.pb.memory[0x9800 + ((scy // 8 + r) % 32) * 32
                                   + (scx // 8 + c) % 32]
                line += chr(t + 32) if t < 96 else "?"
            out.append(line)
        return out

    def row_attrs(self, y):
        """VRAM tile attributes for row y (VBK=1 read, unscrolled)."""
        try:
            self.pb.memory[0xFF4F] = 1
            out = [self.pb.memory[0x9800 + (y << 5) + c] for c in range(20)]
        finally:
            try:
                self.pb.memory[0xFF4F] = 0
            except Exception:
                pass
        return out

    def text_has(self, s):
        return any(s in r for r in self.rows())

    def wait_for(self, cond, ticks=600):
        for _ in range(ticks):
            if cond():
                return True
            self.tick()
        return bool(cond())

    def battle_hud_up(self):
        if self.pb.memory[self.r.g_game] != 2:
            return False
        scx = self.pb.memory[0xFF43]
        scy = self.pb.memory[0xFF42]
        t = self.pb.memory[0x9800 + ((scy // 8 + 7) % 32) * 32
                           + (scx // 8 + 0) % 32]
        return t >= 96

    def close(self):
        self.r.close()
        self.pb.stop(save=False)


def poke_hand_99(d):
    try:
        base = d.r._resolve_battle_base() + BATTLE_HAND
    except Exception:
        return
    for i in range(5):
        t = d.r.rd(base + i * CARD_SIZE + CARD_TYPE, 1)[0]
        if t in ATTACK_TYPES:
            d.pb.memory[base + i * CARD_SIZE + CARD_VALUE] = 99


def cursor_to(d, idx):
    for _ in range(8):
        if d.r.battle_cursor() == idx:
            return True
        d.press("right", settle=10)
    return d.r.battle_cursor() == idx


def win_fight(d):
    """Port of walks.transit_fight: win the live ambush, True on VICTORY."""
    for _round in range(5):
        if not d.wait_for(lambda: d.battle_hud_up(), ticks=30):
            break
        if d.text_has("VICTORY") or d.text_has("DEFEATED"):
            break
        poke_hand_99(d)
        d.wait_for(lambda: d.text_has("TARGET ")
                   or d.text_has("PLAYER TURN"), ticks=180)
        poke_hand_99(d)
        for idx in range(5):
            if not cursor_to(d, idx):
                continue
            if d.r.battle_hand()[idx][0] not in ATTACK_TYPES:
                continue
            for _ in range(3):
                before = d.r.battle_combo_count()
                d.press("a", settle=12)
                if d.r.battle_combo_count() > before:
                    break
            break
        for _ in range(4):
            d.press("select", settle=40)
            if d.text_has("VICTORY") or d.text_has("DEFEATED"):
                break
            if d.wait_for(lambda: d.text_has("DEFEND"), ticks=240):
                break
        if d.text_has("VICTORY") or d.text_has("DEFEATED"):
            break
        for _ in range(4):
            d.press("select", settle=40)
            if d.text_has("VICTORY") or d.text_has("DEFEATED"):
                break
            if d.wait_for(lambda: d.text_has("TARGET ")
                           or d.text_has("PLAYER TURN"), ticks=240):
                break
    if d.text_has("VICTORY"):
        for _ in range(6):
            if ((not d.battle_hud_up() and not d.text_has("VICTORY"))):
                break
            d.press("a", settle=30)
            d.tick(120)
        d.tick(20)
        return True
    return False


SCREEN_TITLE = 9
SCREEN_INTRO = 10
SCREEN_SAVE_LOAD = 8


def boot_to_overworld(d):
    """Press through the main-ROM boot (splash -> notice -> title with
    the TRAVEL DEMO subtitle -> NEW GAME -> slot -> intro) to the field.
    Fresh PyBoy SRAM means empty slots, so one confirm takes the slot."""
    assert d.wait_for(lambda: d.screen() == SCREEN_TITLE, ticks=1200), \
        "no TITLE after boot (screen=%d)" % d.screen()
    assert d.wait_for(lambda: d.text_has("TRAVEL DEMO"), ticks=300), d.rows()
    assert not d.text_has("BATTLE DEMO"), d.rows()
    # Prompt is "PRESS " text plus the 3-tile START button icon
    # (UI_TILE_BUTTON_START_1..3 = 178..180, stamped, not font text).
    assert d.text_has("PRESS "), d.rows()
    scx = d.pb.memory[0xFF43]
    scy = d.pb.memory[0xFF42]
    got = [d.pb.memory[0x9800 + ((scy // 8 + 14) % 32) * 32
                        + (scx // 8 + c) % 32] for c in (11, 12, 13)]
    assert got == [178, 179, 180], got
    print("boot splash/title OK (TRAVEL DEMO subtitle)")
    d.press("start", settle=30)  # PRESS START -> menu
    assert d.wait_for(lambda: d.text_has("NEW GAME"), ticks=300), d.rows()
    assert d.text_has("> CONTINUE"), d.rows()
    d.press("down", settle=12)  # CONTINUE -> NEW GAME
    assert d.wait_for(lambda: d.text_has("> NEW GAME"), ticks=200), d.rows()
    d.press("a", settle=30)  # NEW GAME -> slot pick
    assert d.wait_for(lambda: d.screen() == SCREEN_SAVE_LOAD,
                      ticks=300), "no slot pick (screen=%d)" % d.screen()
    assert d.text_has("SLOT 1:"), d.rows()
    d.press("a", settle=30)  # empty slot -> intro
    assert d.wait_for(lambda: d.screen() == SCREEN_INTRO,
                      ticks=300), "no INTRO (screen=%d)" % d.screen()
    for _ in range(6):
        if d.screen() == SCREEN_OVERWORLD:
            break
        d.press("a", settle=30)  # 4 slides, last drops to the field
    assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                      ticks=300), "no port town after intro (screen=%d)" % d.screen()
    st = d.scene()
    assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
    assert (st["player_x"], st["player_y"]) == (2, 7), st
    print("boot->overworld OK (title -> new game -> intro -> port town)")


# Voyage-board / shop rows (mirror TRAVEL_PLAN_* in src/game/travel.h).
BOARD_DEST, BOARD_METHOD, BOARD_PROV = 0, 1, 2
BOARD_BOOTS, BOARD_UMBRELLA, BOARD_LANTERN, BOARD_LEAVE, BOARD_GO = 3, 4, 5, 6, 7
BOARD_CARRIAGE, BOARD_WALK = 0, 1  # method indices (0=CARRIAGE, 1=FOOT)

# Journey phase (mirrors TravelPhase in src/game/travel.h).
PHASE_BOARD, PHASE_SHOP, PHASE_MARCHING = 0, 1, 2
PHASE_MORNING, PHASE_CAMP = 3, 4
PHASE_NIGHT_CHOICE, PHASE_NIGHT_PRESS = 5, 6
MSG_CAMPED = 13
PLAYER_OAM_X = 38 * 4 + 1  # PLAYER_SPRITE_NUM (38) X byte in shadow_OAM


def travel_phase(d):
    return tbyte(d, "g_travel_phase")


def is_marching(d):
    return travel_phase(d) in (PHASE_MARCHING, PHASE_NIGHT_PRESS)


def prep_clean_road(d, prov=100, gold=100):
    """Silence the open-road pool, disarm ruins, top up HP/prov/gold."""
    if prov is not None:
        _poke_provisions(d, prov)
    if gold is not None:
        d.poke_gold(gold)
    d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
    _fq, _, _, _ = _foot_offsets(d)
    d.pb.memory[_fq] = 0
    d.poke_php(d.r.hero()["max_hp"])


def wait_board(d, ticks=300):
    """Voyage board open: journey screen with the plan view active."""
    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY
                      and travel_phase(d) == PHASE_BOARD,
                      ticks=ticks), (d.screen(), d.rows())
    assert d.wait_for(lambda: d.text_has("TRAVEL") and d.text_has("TO:"),
                      ticks=200), d.rows()


def board_goto(d, idx):
    """Move the board/shop cursor to row idx (shortest wrap direction)."""
    ring = [BOARD_DEST, BOARD_METHOD, BOARD_GO] if travel_phase(d) == PHASE_BOARD else [
        BOARD_PROV, BOARD_BOOTS, BOARD_UMBRELLA, BOARD_LANTERN, BOARD_LEAVE
    ]
    for _ in range(12):
        cur = tbyte(d, "g_travel_choice")
        if cur == idx:
            return
        if cur in ring and idx in ring:
            ci, ti = ring.index(cur), ring.index(idx)
            fwd = (ti - ci) % len(ring)
            bwd = (ci - ti) % len(ring)
            d.press("down" if fwd <= bwd else "up", settle=12)
        else:
            d.press("down", settle=12)
    assert tbyte(d, "g_travel_choice") == idx, (idx, d.rows())


def board_set_method(d, method):
    """Select voyage method (0=CARRIAGE, 1=FOOT) via the BY: selector."""
    board_goto(d, BOARD_METHOD)
    for _ in range(4):
        if tbyte(d, "g_travel_method") == method:
            return
        d.press("right", settle=12)
    assert tbyte(d, "g_travel_method") == method, (method, d.rows())


def board_go_walk(d):
    """Select FOOT (default on board open) and start the journey via START.
    Day 1 opens directly into the morning menu (HUNT/STUDY/RAID/CONTINUE)."""
    if tbyte(d, "g_travel_method") != BOARD_WALK:
        board_set_method(d, BOARD_WALK)
    d.press("start", settle=30)
    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY
                      and travel_phase(d) == PHASE_MORNING
                      and tbyte(d, "g_travel_msg") == 0,
                      ticks=300), (d.screen(), travel_phase(d), d.rows())


def open_board_go(d):
    """Bump the faced signpost (unless the walk-up bump already opened
    it): check the pre-commit info, GO on FOOT."""
    if not (d.screen() == SCREEN_JOURNEY and travel_phase(d) == PHASE_BOARD):
        d.press("a", settle=20)
    wait_board(d)
    assert d.text_has("TO:"), d.rows()
    assert d.text_has("BY:"), d.rows()
    assert d.text_has("FOOT"), d.rows()
    # Stock the test pack so road-mechanic tests exercise the road
    # rather than starving immediately; tests that need a lean or dry
    # pack poke their own value after this.
    _poke_provisions(d, 100)
    board_go_walk(d)


def tbyte(d, name):
    """Raw WRAM travel byte (camp cursor, event, message, phase...)."""
    return d.pb.memory[d.r.sym.wram(name)]


def travel_choice(d):
    """Camp/morning menu cursor (camp SLEEP=0 HUNT=1 STUDY=2 PROV=3
    CONTINUE=4; morning HUNT=0 STUDY=1 RAID=2 MARCH=3)."""
    return tbyte(d, "g_travel_choice")


def wait_idle(d, ticks=400):
    """Camp/menu view: journey screen, not marching/board/shop, no
    message/event overlay.  Resolves rare events cleanly."""
    for _ in range(ticks):
        if d.screen() == SCREEN_JOURNEY:
            phase = travel_phase(d)
            msg = tbyte(d, "g_travel_msg")
            ev = tbyte(d, "g_travel_event")
            if (phase not in (PHASE_BOARD, PHASE_SHOP,
                              PHASE_MARCHING, PHASE_NIGHT_PRESS)
                    and msg == 0 and ev == 0xFF):
                return True
            if msg != 0 and d.text_has("[A] CONTINUE"):
                d.press("a", settle=12)
                continue
            if ev != 0xFF:
                if d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)
                    continue
                if d.text_has("EXPLORE") or d.text_has(">"):
                    d.press("down", settle=10)
                    d.press("a", settle=16)
                    continue
        elif d.screen() == SCREEN_BATTLE:
            assert win_fight(d)
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            continue
        d.tick(1)
    assert False, (d.screen(), travel_phase(d),
                   tbyte(d, "g_travel_event"), tbyte(d, "g_travel_msg"),
                   d.rows())


def _unlock_smuggler_travel(d):
    byte_idx, bit = flag_bit(STORY_FLAG_SMUGGLER_DONE)
    d.pb.memory[d.r.state + OFF_FLAGS + byte_idx] |= (1 << bit)


def boot_to_signpost(d):
    """Boot to Port Town signpost with the voyage board one bump away
    (unlocks smuggler flag for isolated road-mechanics unit tests)."""
    boot_to_overworld(d)
    _unlock_smuggler_travel(d)
    d.press("right")
    d.press("right")
    st = d.scene()
    assert (st["player_x"], st["player_y"]) == (4, 7), st


def boot_to_journey(d):
    boot_to_signpost(d)
    open_board_go(d)
    assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
    print("boot->journey OK")


def select_foot(d):
    # board GO opens the day-1 morning menu: march out so the hero
    # auto-marches to the first white checkpoint and stops at the camp
    # decision menu.
    if travel_phase(d) == PHASE_MORNING:
        march_out(d)
    wait_idle(d)
    assert travel_choice(d) == 0, travel_choice(d)  # STAY default
    print("foot selected OK")


def test_ambush():
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        gold0 = d.gold()
        wins = 0
        # first event: march until the ambush stages (forced pool)
        _force_pool(d, "ambush_slimes")
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), "no battle (screen=%d)" % d.screen()
        assert win_fight(d), "ambush not won"
        wins += 1
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume"
        assert d.text_has("+8G +1P LOOT!"), d.rows()
        assert d.gold() == gold0 + 8, "gold %d -> %d" % (gold0, d.gold())
        print("ambush victory +8G OK (gold %d -> %d)" % (gold0, d.gold()))
        d.press("a", settle=20)  # dismiss loot msg
        # walk on a while (more ambushes may fire: fight them). Arrival
        # itself is covered by the full/premium trips (this tuning uses
        # a long route so retries can never strand it).
        for _ in range(12):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_PORT_TOWN:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "follow-up ambush lost?"
                wins += 1
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)  # dismiss loot msg
            elif d.screen() == SCREEN_JOURNEY:
                if _idle_cursor(d) is not None:
                    assert camp_sleep(d) == "dawned", d.rows()
                    continue
                else:
                    d.press("a", settle=30)  # AMBUSH! staged: fight
            else:
                d.tick(30)
        st = d.scene()
        assert st["scene_id"] in (SCENE_ACT2_PORT_TOWN, SCENE_ACT2_FIELD), st
        assert d.gold() == gold0 + 8 * wins, "gold %d, wins %d" \
            % (d.gold(), wins)
        print("walk-on OK after %d ambush wins; gold %d" % (wins, d.gold()))
    finally:
        d.close()


def test_help(help_it):
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _force_pool(d, "traveler_help")
        gold0 = d.gold()
        assert _march_until_text(d, ["TRAVELER NEEDS"]) == "TRAVELER NEEDS", d.rows()
        total0 = d.total_steps()
        if not help_it:
            d.press("down", settle=12)  # toggle to IGNORE
            assert d.wait_for(lambda: d.text_has(">IGNORE"), ticks=200), \
                d.rows()
        else:
            # The choice row paints after the header: wait for it.
            assert d.wait_for(lambda: d.text_has("> HELP"), ticks=200), \
                d.rows()
        total0 = d.total_steps()
        d.press("a", settle=30)  # confirm
        if help_it:
            # 50/50 risk branch: assert whichever outcome rolled. The
            # detour costs a clock tick now (trip steps never extend).
            if d.wait_for(lambda: d.text_has("YOU SHARE"), ticks=120):
                assert d.text_has("+15G +1 HOUR"), d.rows()
                assert d.gold() == gold0 + 15, "gold %d" % d.gold()
                print("help OK (success branch): +15G, detour +1 tick")
            elif d.wait_for(lambda: d.text_has("EMPTY PURSE."), ticks=120):
                assert d.text_has("+1 HOUR"), d.rows()
                assert d.gold() == gold0, "gold changed %d" % d.gold()
                print("help OK (fail branch): no gold, detour +1 tick")
            else:
                assert False, d.rows()
            d.press("a", settle=20)  # dismiss
            assert d.total_steps() == total0, d.total_steps()
        else:
            assert d.wait_for(lambda: d.text_has("YOU WALK ON"), ticks=300), \
                d.rows()
            assert d.gold() == gold0, "gold changed %d" % d.gold()
            total0 = d.total_steps()
            d.press("a", settle=20)
            assert d.total_steps() == total0, d.total_steps()
            print("ignore OK: no reward, schedule kept")
        # walk on a while (ignoring everything): progress without arrival
        # asserts here (arrival is covered by the full/ambush trips)
        for _ in range(12):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_PORT_TOWN:
                break
            if d.screen() == SCREEN_JOURNEY:
                if _idle_cursor(d) is not None:
                    assert camp_sleep(d) == "dawned", d.rows()
                    continue
                if d.text_has("TRAVELER NEEDS"):
                    d.press("down", settle=12)
                    d.press("a", settle=20)
                    d.wait_for(lambda: d.text_has("YOU WALK ON"), ticks=300)
                    d.press("a", settle=20)
                else:
                    d.tick(25)  # auto-walk on (no manual steps)
            else:
                d.tick(30)
        st = d.scene()
        assert st["scene_id"] in (SCENE_ACT2_PORT_TOWN, SCENE_ACT2_FIELD), st
        print("walk-on OK")
    finally:
        d.close()


def _force_starve_ambush(d):
    """Drain provisions to 0, sleep once dry (day 1 starving, no faint
    yet), then seed g_rng_state so the starving ambush roll hits on a
    marching micro-step. Ruins are disarmed (they would preempt)."""
    import struct
    addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
    raw = struct.pack("<h", 0)
    d.pb.memory[addr] = raw[0]
    d.pb.memory[addr + 1] = raw[1]
    d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
    _fq0, _, _, _ = _foot_offsets(d)
    d.pb.memory[_fq0] = 0  # silence the pool: only the starve picker stages
    d.tick(2)
    assert d.prov() == 0, d.prov()
    if _idle_cursor(d) is not None:
        # Sleep dry WITHOUT marching out (camp_sleep's B would march
        # a tick on the live stream first): dismiss into the morning
        # menu, which holds the march with zero ticks burned.
        d.press("a", settle=30)  # SLEEP, dry day 1, no faint yet
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
        d.press("a", settle=12)  # dismiss WAKE
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        assert not is_marching(d), d.rows()
    # g_rng_state = 0x0200 -> next SHARED xorshift16 is 0x0301
    # (hi byte 3 < 14). March out with B: the first auto-step is the
    # seeded draw, so the starving ambush stages at once.
    _poke_u16(d, "g_rng_state", 0x0200)
    d.tick(2)
    march_out(d)  # B, retrying dropped presses
    assert d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=600), d.rows()


def test_unprepared():
    """No minimum provisions gate: walking with 0 provisions starts
    immediately into the day-1 morning menu (HUNT/STUDY/RAID/CONTINUE)
    instead of refusing or marching straight off.  On day 1 the hero
    can immediately HUNT (foraging provisions from 0), STUDY, or RAID,
    and choosing CONTINUE starts marching."""
    d = D()
    try:
        boot_to_signpost(d)
        gold0 = d.gold()
        _poke_provisions(d, 0)
        d.press("a", settle=20)  # bump the signpost: board opens at once
        wait_board(d)
        board_set_method(d, BOARD_WALK)
        board_goto(d, BOARD_GO)
        d.press("a", settle=30)  # GO on FOOT with 0 prov: starts immediately
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY
                          and menu_open(d), ticks=300), d.rows()
        assert tbyte(d, "g_travel_day") == 1, tbyte(d, "g_travel_day")
        assert tbyte(d, "g_travel_tick") == 0, tbyte(d, "g_travel_tick")
        assert not is_marching(d), "started marching instead of day-1 morning menu"
        assert d.gold() == gold0, "foot start cost gold"
        assert d.day() == 180, d.day()
        chrome_cursor(d, 0)  # HUNT highlighted by default
        print("unprepared OK: 0 prov enters day-1 morning menu (not marching)")
        # Silence open-road pool and give plenty of distance so HUNT/STUDY
        # stay on day 1 cleanly.
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0  # CLEAR (16 day ticks)
        # Immediate HUNT from 0 provisions (seed 32 rolls 41 > 40 hungry hurt cut).
        _poke_u16(d, "g_travel_rng", 32)
        d.tick(2)
        d.press("a", settle=30)  # HUNT
        d.tick(30)
        assert d.text_has("YOU HUNT DEER."), d.rows()
        got = tbyte(d, "g_travel_amount")
        assert d.prov() == max(0, got - 2), (d.prov(), got)
        assert tbyte(d, "g_travel_tick") == 6, tbyte(d, "g_travel_tick")
        assert tbyte(d, "g_travel_mdist") == 17, tbyte(d, "g_travel_mdist")
        d.press("a", settle=12)  # dismiss, back to day-1 morning menu
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        print("unprepared OK: immediate day-1 HUNT (+%d prov, -2 cost)" % got)
        # Immediate STUDY on day 1 (seed 2 saves 2 hours).
        menu_goto(d, 1)  # STUDY
        chrome_cursor(d, 1)
        _poke_u16(d, "g_travel_rng", 2)
        d.tick(2)
        d.press("a", settle=30)  # STUDY
        d.tick(30)
        assert d.text_has("YOU STUDY MAP."), d.rows()
        assert tbyte(d, "g_travel_tick") == 10, tbyte(d, "g_travel_tick")
        assert tbyte(d, "g_travel_mdist") == 15, tbyte(d, "g_travel_mdist")
        d.press("a", settle=12)  # dismiss, back to day-1 morning menu
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        print("unprepared OK: immediate day-1 STUDY")
        # Choosing CONTINUE actually starts marching.
        menu_goto(d, 3)  # CONTINUE
        chrome_cursor(d, 3)
        d.press("a", settle=20)
        assert d.wait_for(lambda: travel_phase(d) == PHASE_MARCHING,
                          ticks=300), (travel_phase(d), d.rows())
        print("unprepared OK: CONTINUE starts marching")
    finally:
        d.close()
    # Second pass: immediate day-1 RAID from 0 provisions enters the arena.
    d = D()
    try:
        boot_to_signpost(d)
        _poke_provisions(d, 0)
        d.press("a", settle=20)
        wait_board(d)
        board_go_walk(d)
        menu_goto(d, 2)  # RAID
        chrome_cursor(d, 2)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=600), d.rows()
        assert d.scene()["scene_id"] == SCENE_ARENA_RUINS, d.scene()
        assert tbyte(d, "g_travel_in_ruins") == TRAVEL_DETOUR_RAID
        print("unprepared OK: immediate day-1 RAID enters arena")
    finally:
        d.close()


def _poke_provisions(d, v):
    import struct
    paddr = d.r.state + OFF_VARIABLES + 2 * (VARIABLE_ID_PROVISIONS - 1)
    raw = struct.pack("<h", v)
    d.pb.memory[paddr] = raw[0]
    d.pb.memory[paddr + 1] = raw[1]
    d.tick(2)


def _poke_variable(d, vid, v):
    import struct
    paddr = d.r.state + OFF_VARIABLES + 2 * (vid - 1)
    raw = struct.pack("<h", v)
    d.pb.memory[paddr] = raw[0]
    d.pb.memory[paddr + 1] = raw[1]
    d.tick(2)


def _travel_weather(d):
    return d.pb.memory[d.r.sym.wram("g_travel_weather")]


def _travel_future(d):
    base = d.r.sym.wram("g_travel_wx_future")
    return [d.pb.memory[base + i] for i in range(4)]


def test_defeat():
    """Lose the ambush on purpose: empty turns until DEFEATED, then
    capture by kobolds -- never a game over on the road. The hero
    wakes in the kobold camp at full HP with all cards kept, the
    journey abandoned, gold untouched."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        gold0 = d.gold()
        deck0 = d.r.deck_count()
        max_hp = d.r.hero()["max_hp"]
        _force_starve_ambush(d)
        d.poke_day(10)
        d.pb.memory[d.r.sym.wram("g_travel_trip_days")] = 3
        d.poke_php(3)  # quick deterministic defeat (2 hits)
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), "no battle"
        # stage nothing, execute empty turns until the enemy wins
        for _ in range(80):
            if d.text_has("VICTORY") or d.text_has("DEFEATED"):
                break
            if d.text_has("TARGET ") or d.text_has("PLAYER TURN"):
                d.press("select", settle=40)
            elif d.text_has("DEFEND"):
                d.press("select", settle=40)
            else:
                d.tick(30)
        assert d.text_has("DEFEATED"), "enemy never won"
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=600), "no camp after defeat (screen=%d)" \
            % d.screen()
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_KOBOLD_CAMP, st
        assert (st["player_x"], st["player_y"]) == (10, 7), st
        assert d.r.hero()["hp"] == max_hp, d.r.hero()
        assert d.r.deck_count() == deck0, (deck0, d.r.deck_count())
        assert d.gold() == gold0, "gold changed on defeat"
        assert d.day() == 7, (d.day(), "expected 10 - 3 settled trip days")
        assert d.pb.memory[d.r.sym.wram("g_travel_active")] == 0, \
            "journey not abandoned on capture"
        print("defeat OK: captured, full HP, cards kept, camp, trip days settled")
    finally:
        d.close()


FAINT_SEEDS = {"safe": 2, "robbed": 12, "origin": 1, "capture": 73}
FAINT_CODES = {"safe": 0, "robbed": 1, "origin": 2, "capture": 3}


def _faint_run(seed, deck_setup=None):
    """Boot, pin a 2-day starving streak directly, then SLEEP once: the
    sleep's faint check draws the forced shared-RNG roll and stages
    the outcome. deck_setup optionally rewrites the deck after boot.
    Returns (d, outcome, deck_before, max_hp); the caller owns the
    session. (Marching dry is NOT used: every road tick would ambush
    and every victory would feed the hero, so the streak could never
    complete -- sleeps are the only starving-day source now.)"""
    d = D()
    boot_to_journey(d)
    select_foot(d)
    max_hp = d.r.hero()["max_hp"]
    d.poke_php(max_hp)
    if deck_setup is not None:
        deck_setup(d)
    deck_before = d.r.deck_count()
    # Dry belly AND pinned streak: the burn would clear a streak pinned
    # over a full belly (only days begun at zero count), so both.
    _poke_provisions(d, 0)
    assert d.prov() == 0, d.prov()
    d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 2
    _poke_u16(d, "g_rng_state", seed)
    d.tick(2)
    # No shared-RNG draws happen between the poke and the faint roll
    # (safe sleep: no lantern blowout check without a lantern, burn
    # and dawn roll the weather/travel streams only), so the outcome
    # is a pure function of the seed.
    assert _idle_cursor(d) is not None, d.rows()
    d.press("a", settle=30)  # sleep -> faint check draws the seeded roll
    assert d.wait_for(lambda: d.text_has("YOU FAINT")
                      or d.text_has("KOBOLDS TOOK YOU"), ticks=300), d.rows()
    return (d, d.pb.memory[d.r.sym.wram("g_travel_faint")],
            deck_before, max_hp)


def _stack_deck_duplicates(d):
    """Rewrite the deck head to 4xA + 4xB (ids already owned and
    decked), keeping the count, so the robbery must pick distinct
    copies to take 3 cards. Stashes the stacked multiset on d."""
    base = d.r.state + OFF_CARDS_DECK
    ids = [d.pb.memory[base + i] for i in range(d.r.deck_count())]
    a = ids[0]
    b = next((x for x in ids if x != a), None)
    assert b is not None, "deck has a single identity"
    for i in range(4):
        d.pb.memory[base + i] = a
        d.pb.memory[base + 4 + i] = b
    d.tick(2)
    d._stacked = sorted(d.pb.memory[base + i]
                        for i in range(d.r.deck_count()))


def test_robbed_duplicates():
    """Duplicate-heavy deck: 4 copies each of two ids, forced robbed
    roll. Exactly 3 cards leave and no id is taken twice."""
    d, outcome, deck_before, max_hp = None, None, None, None
    try:
        d, outcome, deck_before, max_hp = _faint_run(
            FAINT_SEEDS["robbed"], _stack_deck_duplicates)
        assert outcome == FAINT_CODES["robbed"], (outcome, d.rows())
        base = d.r.state + OFF_CARDS_DECK
        before = list(d._stacked)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=600), d.screen()
        after = sorted(d.pb.memory[base + i]
                       for i in range(d.r.deck_count()))
        removed = list(before)
        for c in after:
            removed.remove(c)
        assert len(removed) == 3, (before, after)
        assert len(set(removed)) == 3, (before, after, removed)
        assert d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN, d.scene()
        assert d.r.hero()["hp"] == 5, d.r.hero()
        print("robbed-dup OK: 3 distinct cards taken %s" % (removed,))
    finally:
        if d is not None:
            d.close()


def test_faint_all():
    """All four faint outcomes via forced shared-RNG rolls: safe and
    robbed arrive at the destination (robbed at 5 HP minus 3 deck
    cards), origin returns to the field start at 5 HP, capture wakes
    in the kobold camp at full HP and escapes south to the field."""
    for name in ("safe", "robbed", "origin", "capture"):
        d = None
        try:
            d, outcome, deck0, max_hp = _faint_run(FAINT_SEEDS[name])
            assert outcome == FAINT_CODES[name], (name, outcome, d.rows())
            trip_before = d.trip_days()
            day_before = d.day()
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                              ticks=600), (name, d.screen())
            assert d.day() == day_before - trip_before, \
                (name, day_before, trip_before, d.day())
            assert d.trip_days() == 0, (name, d.trip_days())
            st = d.scene()
            hero = d.r.hero()
            if name == "safe":
                assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
                assert hero["hp"] == max_hp, hero
            elif name == "robbed":
                assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
                assert hero["hp"] == 5, hero
                assert d.r.deck_count() == deck0 - 3, (deck0,
                                                      d.r.deck_count())
            elif name == "origin":
                assert st["scene_id"] == SCENE_ACT2_FIELD, st
                assert (st["player_x"], st["player_y"]) == (5, 8), st
                assert hero["hp"] == 5, hero
            else:
                assert st["scene_id"] == SCENE_ACT2_KOBOLD_CAMP, st
                assert (st["player_x"], st["player_y"]) == (10, 7), st
                assert hero["hp"] == max_hp, hero
                assert d.r.deck_count() == deck0, (deck0,
                                                  d.r.deck_count())
                # Losing inside the camp re-captures (never a game
                # over): pick the losing fight at 1 HP, then wake at
                # spawn at full HP with the journey still abandoned.
                d.poke_php(1)
                for _ in range(30):
                    if d.screen() == SCREEN_BATTLE:
                        break
                    prev_y = d.scene()["player_y"]
                    d.press("down", settle=12)
                    if d.scene()["player_y"] == prev_y and \
                            d.screen() == SCREEN_OVERWORLD:
                        d.press("a", settle=20)  # engage the blocker
                assert d.screen() == SCREEN_BATTLE, d.screen()
                for _ in range(80):
                    if d.text_has("VICTORY") or d.text_has("DEFEATED"):
                        break
                    if d.text_has("TARGET ") or d.text_has("PLAYER TURN"):
                        d.press("select", settle=40)
                    elif d.text_has("DEFEND"):
                        d.press("select", settle=40)
                    else:
                        d.tick(30)
                assert d.text_has("DEFEATED"), "camp guard never won"
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                                  ticks=600), "no re-capture"
                st = d.scene()
                assert st["scene_id"] == SCENE_ACT2_KOBOLD_CAMP, st
                assert (st["player_x"], st["player_y"]) == (10, 7), st
                assert d.r.hero()["hp"] == max_hp, d.r.hero()
                assert d.pb.memory[d.r.sym.wram("g_travel_active")] == 0
                print("faint OK: capture re-capture on camp defeat")
                # Escape south: the (10,10) guard blocks the column, so
                # bump it with A, win the fair fight, and walk out.
                for _ in range(30):
                    st = d.scene()
                    if st["scene_id"] == SCENE_ACT2_FIELD:
                        break
                    if d.screen() == SCREEN_BATTLE:
                        assert win_fight(d), "camp guard lost"
                        d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                                   ticks=600)
                        continue
                    assert d.screen() == SCREEN_OVERWORLD, d.screen()
                    prev_y = d.scene()["player_y"]
                    d.press("down", settle=12)
                    if d.scene()["player_y"] == prev_y and \
                            d.screen() == SCREEN_OVERWORLD:
                        d.press("a", settle=20)  # engage the blocker
                st = d.scene()
                assert st["scene_id"] == SCENE_ACT2_FIELD, st
                assert (st["player_x"], st["player_y"]) == (5, 7), st
            assert d.pb.memory[d.r.sym.wram("g_travel_active")] == 0, \
                (name, "journey not abandoned")
            print("faint OK: %s outcome=%d scene=%s hp=%s" %
                  (name, outcome, st, hero))
        finally:
            if d is not None:
                d.close()


def test_flee():
    """Fleeing is impossible on the road: B with an empty combo plays
    the back bloup and the battle continues (no FLED!, no resume).
    Win it normally to prove the fight is still winnable."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _force_starve_ambush(d)
        _poke_provisions(d, 100)  # the ambush is staged; stock up so the
        d.poke_php(d.r.hero()["max_hp"])  # victory-day toll can't faint
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert d.pb.memory[d.r.sym.wram("g_audio_current_track")] == 2, \
            "expected MUSIC_BATTLE"
        assert d.wait_for(lambda: d.text_has("TARGET "), ticks=600)
        d.press("b", settle=40)  # flee attempt with empty combo
        assert d.wait_for(lambda: d.text_has("TARGET ")
                          or d.text_has("PLAYER TURN"), ticks=300), d.rows()
        assert not d.text_has("FLED!"), d.rows()
        assert d.screen() == SCREEN_BATTLE, d.screen()
        assert d.r.battle_combo_count() == 0, d.r.battle_combo_count()
        print("flee blocked OK: battle continues, no FLED!")
        assert win_fight(d), "road ambush not won after blocked flee"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume after victory"
        d.press("a", settle=20)  # dismiss the loot message
        # The starve-test checkpoints were pushed 250 cols out, so no
        # checkpoint can stop the rest of the trip, and a starving
        # victor would faint on the victory-day toll (by design):
        # provision and patch up (like the other poke setups), then
        # walk the trip home to town, declining events and winning
        # fights.  The point under test (flee blocked, fight winnable,
        # journey resumes) already passed above.
        _poke_provisions(d, 100)
        max_hp = d.r.hero()["max_hp"]
        for _ in range(600):
            if d.screen() == SCREEN_OVERWORLD:
                break
            d.poke_php(max_hp)
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "post-victory road fight lost?"
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                           ticks=600)
                d.press("a", settle=20)
            elif d.text_has("[A] CONTINUE"):
                d.press("a", settle=12)
            elif _idle_cursor(d) is not None:
                assert camp_sleep(d) == "dawned", d.rows()
                continue
            elif tbyte(d, "g_travel_event") != 0xFF:
                if d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)
                else:
                    d.press("down", settle=12)
                    d.press("a", settle=16)
            else:
                d.tick(10)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("flee-blocked victory OK: journey completes at town")
    finally:
        d.close()


def test_days():
    """Day counter (tick model): marching burns ticks, never days;
    camp sleeps burn exactly 1 day (snow: 2) at today's rate;
    victories burn their victory_days; zero flips the Lord supreme
    (buffed late ambushes). All pools silenced except where forced."""
    d = D()
    try:
        boot_to_journey(d)
        _poke_provisions(d, 100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0  # silence the road pool for the cadence part
        d.tick(2)
        select_foot(d)
        assert d.day() == 180, d.day()
        assert d.trip_days() == 0, d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()  # sleep #1: trip 0->1
        assert d.trip_days() == 1, d.trip_days()
        assert d.day() == 180, d.day()  # global frozen mid-trip
        # Marching burns ticks, never days (B x5 on a long leg).
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 60
        t0 = tbyte(d, "g_travel_tick")
        m0 = tbyte(d, "g_travel_mdist")
        f0 = d.prov()
        trip0 = d.trip_days()
        for _ in range(5):
            d.press("b", settle=12)  # one instant micro-step each
        assert tbyte(d, "g_travel_tick") == t0 + 5, (t0, tbyte(d, "g_travel_tick"))
        assert tbyte(d, "g_travel_mdist") == m0 - 5, (m0, tbyte(d, "g_travel_mdist"))
        assert d.day() == 180, d.day()
        assert d.trip_days() == trip0, d.trip_days()
        assert d.prov() == f0, d.prov()
        print("day burn OK: 5 marched ticks burn no days, no prov")
        # Camp sleep tallies exactly 1 trip day at today's rate.
        # Extend the short road so the march reaches a camp instead
        # of arriving (2 markers: camp, then destination).
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 6
        assert _march_to_camp(d), d.rows()
        f0 = d.prov()
        trip0 = d.trip_days()
        rate0 = tbyte(d, "g_travel_wrate")
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() == trip0 + 1, d.trip_days()
        assert d.day() == 180, d.day()
        assert d.prov() == f0 - rate0, (f0, d.prov(), rate0)
        print("day burn OK: sleep +1 trip day, -%d prov at today's rate" % rate0)
        # Snow sleep tallies 2 trip days (extend the short road so a
        # third camp exists instead of arriving).
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 5
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 5
        assert _march_to_camp(d), d.rows()
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 6  # SNOW tonight
        f0 = d.prov()
        trip0 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() == trip0 + 2, d.trip_days()
        assert d.day() == 180, d.day()
        assert d.prov() <= f0 - 2, (f0, d.prov())
        print("day burn OK: snow sleep +2 trip days")
        # Victory burns its victory_days into the trip tally (global
        # untouched mid-trip): force ambushes, win twice.
        _force_pool(d, "ambush_slimes")
        trip0 = d.trip_days()
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.trip_days() == trip0 + 1, d.trip_days()
        assert d.day() == 180, d.day()
        assert d.text_has("+8G +1P LOOT!")
        print("day burn OK: victory +1 trip day, global untouched")
        d.press("a", settle=20)  # dismiss
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.trip_days() == trip0 + 2, d.trip_days()
        assert d.day() == 180, d.day()
        d.press("a", settle=20)  # dismiss
        # Post-Convergence ambushes use late HP: poke the global to 0.
        d.poke_day(0)
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        assert d.day() == 0, d.day()
        d.press("a", settle=30)  # fight the buffed slime
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert d.wait_for(lambda: d.battle_hud_up(), ticks=120)
        assert d.r.battle_enemy_hp(0) == 16, d.r.battle_enemy_hp(0)
        print("late ambush OK: 16 HP slime at DAY 0")
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.day() == 0, d.day()  # poked, never negative
    finally:
        d.close()


def test_premium():
    """Paid carriage: deducts fare, arrives instantly, no days, no events."""
    d = D()
    try:
        boot_to_signpost(d)
        d.poke_gold(300)
        assert d.gold() == 300, d.gold()
        d.press("a", settle=20)  # bump the signpost: board opens at once
        wait_board(d)
        assert d.text_has("TO: SWAMP"), d.rows()
        assert d.text_has("BY: FOOT"), d.rows()
        board_set_method(d, BOARD_CARRIAGE)
        assert d.wait_for(lambda: d.text_has("BY: CARRIAGE"), ticks=120), d.rows()
        assert d.text_has("INSTANT 250G"), d.rows()
        # Instant carriage has 0 danger skulls on row 8 cols 12-16.
        skulls = [d.pb.memory[0x9800 + 8 * 32 + 12 + i] for i in range(5)]
        assert skulls == [0, 0, 0, 0, 0], skulls
        d.press("start", settle=30)  # START launches carriage: pay and arrive
        assert d.wait_for(lambda: d.scene()["scene_id"] == SCENE_ACT2_SWAMP,
                          ticks=600), d.scene()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        assert d.gold() == 50, d.gold()  # 300 - 250 fare
        assert d.day() == 180, d.day()  # instantaneous: no days burned
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        print("premium OK: -250G, instant arrival, day untouched")
    finally:
        d.close()


def test_nogold():
    """Too poor for the carriage: NEED GOLD! on the board, no travel,
    gold kept; B backs out to Port Town."""
    d = D()
    try:
        boot_to_signpost(d)
        assert d.gold() == 100, d.gold()
        d.press("a", settle=20)  # bump the signpost: board opens at once
        wait_board(d)
        board_set_method(d, BOARD_CARRIAGE)
        d.press("start", settle=20)  # GO carriage: refused
        assert d.wait_for(lambda: d.text_has("NEED GOLD!"),
                          ticks=300), d.rows()
        assert d.gold() == 100, d.gold()
        assert d.screen() == SCREEN_JOURNEY, d.screen()
        assert travel_phase(d) == PHASE_BOARD, "board closed on refusal"
        assert d.day() == 180, d.day()
        d.press("b", settle=20)  # back out of the board
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), "B did not exit the board"
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (4, 7), st
        print("nogold + B-backout OK: refused, gold/days untouched, exited")
    finally:
        d.close()


def wait_shop(d, ticks=300):
    """Merchant shop open (supply view in shop mode)."""
    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY
                      and travel_phase(d) == PHASE_SHOP,
                      ticks=ticks), (d.screen(), d.rows())


def boot_to_merchant(d):
    """Boot to Port Town merchant with the shop one bump away."""
    boot_to_overworld(d)
    d.press("right", settle=20)
    st = d.scene()
    assert (st["player_x"], st["player_y"]) == (3, 7), st


def test_supply():
    """Field merchant runs the supply shop: provisions with gold
    (single + bulk quantity), then LEAVE backs out unmoved.  The
    signpost board no longer sells."""
    d = D()
    try:
        boot_to_merchant(d)
        d.press("down", settle=12)  # bump the merchant: shop opens
        wait_shop(d)
        assert d.text_has("SUPPLY"), d.rows()
        assert d.text_has("PROV"), d.rows()
        assert d.text_has("LEAVE"), d.rows()
        assert d.text_has("BOOTS"), d.rows()
        assert d.text_has("UMBRELLA"), d.rows()
        assert d.text_has("LANTERN"), d.rows()
        assert not d.text_has("FOOT"), d.rows()
        assert not d.text_has("DAYS"), d.rows()
        assert d.prov() == 4, d.prov()
        assert d.gold() == 100, d.gold()
        assert d.wait_for(lambda: d.text_has("<1>"), ticks=300), d.rows()
        board_goto(d, BOARD_PROV)
        d.press("a", settle=20)  # buy 1 PROV (8G, field road price)
        assert d.gold() == 92, d.gold()
        assert d.prov() == 5, d.prov()
        d.press("right", settle=12)  # lock in a quantity of 2
        assert d.wait_for(lambda: d.text_has("<2>"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("16G"), ticks=300), d.rows()
        d.press("a", settle=20)  # buy 2 PROV at once (16G)
        assert d.gold() == 76, d.gold()
        assert d.prov() == 7, d.prov()
        print("supply OK: single + bulk quantity buy")
        assert d.text_has("BOUGHT!"), d.rows()
        print("supply OK: bought message")
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)  # leave
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (3, 7), st
        print("supply OK: merchant shop, hero unmoved on LEAVE")
        print("supply OK: bought provisions, left unmoved")
    finally:
        d.close()


def _gear_var(d):
    """Travel-gear bitmask (VARIABLE_ID_TRAVEL_GEAR = 14)."""
    return d.r.variable(14)


_GEAR_JSON = None


def _gear_json():
    """Gear tuning, the same source the ROM tables compile from."""
    global _GEAR_JSON
    if _GEAR_JSON is None:
        import json
        _GEAR_JSON = {}
        for slot in ("boots", "umbrella", "lantern"):
            with open("gear/%s.json" % slot, encoding="utf-8") as f:
                _GEAR_JSON[slot] = json.load(f)["tiers"]
    return _GEAR_JSON


def _gear_price(slot, tier):
    """Shop price of a 1-based tier (upgrade target)."""
    return _gear_json()[slot][tier - 1]["price"]


def _gear_wear(slot, tier):
    """Durability percent spent per burned travel day (gear/*.json)."""
    return _gear_json()[slot][tier - 1]["usage_per_day"]


def test_gear():
    """Per-road fixed tiers (field 1, town 2, desolate 3): each
    board stocks exactly its tier per slot (lantern clamps to its
    2-tier max).  Buying replaces the old kit at 100; a matching worn
    tier FIXes; a better tier shows MAX; a short purse reports NEED
    GOLD!.  Tier+durability vars and HERO material names are asserted
    per leg; boot shave per tier via staged kits below."""
    d = D()
    try:
        boot_to_merchant(d)
        d.press("down", settle=12)  # bump the merchant: shop opens
        wait_shop(d)
        assert d.wait_for(lambda: d.text_has("SUPPLY"), ticks=200), d.rows()
        assert d.wait_for(lambda: d.text_has("GOLD: 100"),
                          ticks=300), d.rows()
        assert _gear_var(d) == 0, _gear_var(d)
        gold = 100
        # Field merchant stocks tier 1 only: a staged tier-2 pair is
        # better than anything here (MAX, never a downgrade sale).
        _poke_slot(d, 15, 2, 100)
        board_goto(d, BOARD_BOOTS)  # BOOTS row
        assert d.wait_for(lambda: d.text_has("> BOOTS MAX"),
                          ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.gold() == gold, d.gold()
        assert d.text_has("OWNED!"), d.rows()
        print("gear OK: field merchant refuses downgrade (MAX/OWNED!)")
        _poke_slot(d, 15, 0, 0)
        board_goto(d, BOARD_PROV)  # repaint
        board_goto(d, BOARD_BOOTS)  # BOOTS row, repainted
        assert d.wait_for(lambda: d.text_has("> BOOTS %dG" % _gear_price("boots", 1)),
                          ticks=200), d.rows()
        d.press("a", settle=20)
        gold -= _gear_price("boots", 1)
        assert d.gold() == gold, d.gold()
        assert d.r.variable(15) == (1 | (100 << 8)), d.r.variable(15)
        assert d.text_has("BOOTS MAX"), d.rows()
        assert d.text_has("BOUGHT!"), d.rows()
        print("gear OK: cloth boots bought (tier 1 @100%)")
        d.press("a", settle=20)  # re-press: topped and fresh, no charge
        assert d.gold() == gold, d.gold()
        assert d.text_has("OWNED!"), d.rows()
        print("gear OK: cloth re-press reports OWNED, gold kept")
        # Umbrella then lantern at tier 1; the purse runs dry on the
        # lantern (NEED GOLD!), then a top-up buys it.
        board_goto(d, BOARD_UMBRELLA)
        assert d.wait_for(lambda: d.text_has("> UMBRELLA %dG" % _gear_price("umbrella", 1)),
                          ticks=200), d.rows()
        d.press("a", settle=20)
        gold -= _gear_price("umbrella", 1)
        assert d.gold() == gold, d.gold()
        assert d.r.variable(16) == (1 | (100 << 8)), d.r.variable(16)
        assert d.text_has("UMBRELLA MAX"), d.rows()
        print("gear OK: wooden umbrella bought (tier 1 @100%)")
        board_goto(d, BOARD_LANTERN)
        assert d.wait_for(lambda: d.text_has("> LANTERN %dG" % _gear_price("lantern", 1)),
                          ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.gold() == gold, d.gold()
        assert d.text_has("NEED GOLD!"), d.rows()
        print("gear OK: candle refused on a short purse (NEED GOLD!)")
        d.poke_gold(_gear_price("lantern", 1))
        gold = _gear_price("lantern", 1)
        d.press("a", settle=20)
        gold -= _gear_price("lantern", 1)
        assert d.gold() == gold, d.gold()
        assert (_gear_var(d) & 0x07) == 7, _gear_var(d)
        assert (d.r.variable(14) & 0x18) == 0x08, d.r.variable(14)
        assert d.text_has("LANTERN MAX"), d.rows()
        print("gear OK: candle bought (tier 1, MAX row)")
        # HERO tab: tier-1 material names + durability.
        board_goto(d, BOARD_LEAVE)
        assert d.wait_for(lambda: d.text_has("> LEAVE"), ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        _hero_open(d)
        assert _hero_row(d, "BOOTS")[9:14] == "CLOTH", d.rows()
        assert _hero_row(d, "UMBRELLA")[9:15] == "WOODEN", d.rows()
        assert _hero_row(d, "LANTERN")[9:15] == "CANDLE", d.rows()
        print("gear OK: HERO shows CLOTH/WOODEN/CANDLE @100")
        d.press("b", settle=20)  # close quick screen
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        # Walk FIELD ROAD to town: town merchant stocks tier 2.
        _poke_provisions(d, 60)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        d.press("left", settle=20)
        d.press("left", settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("down", settle=20)  # bump the signpost: board opens
        wait_board(d)
        board_go_walk(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_PORT_TOWN, "field->town")
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("gear OK: reached town")
        # Town merchant (3,8): the shop stocks tier 2.
        _settle_overworld(d)
        d.press("right", settle=14)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (3, 7), st
        d.press("down", settle=14)  # bump the merchant: shop opens
        wait_shop(d)
        assert d.wait_for(lambda: d.text_has("SUPPLY"), ticks=300), d.rows()
        # Tier-2 rows replace the tier-1 kit at the tier-2 price.
        board_goto(d, BOARD_BOOTS)  # BOOTS row
        assert d.wait_for(lambda: d.text_has("> BOOTS %dG" % _gear_price("boots", 2)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("boots", 2))
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(15) == (2 | (100 << 8)), d.r.variable(15)
        assert d.text_has("BOOTS MAX"), d.rows()
        print("gear OK: rubber boots replace cloth (tier 2 @100%)")
        # A worn tier-2 pair FIXes at half price here.
        _poke_slot(d, 15, 2, 50)
        board_goto(d, BOARD_PROV)  # repaint
        board_goto(d, BOARD_BOOTS)  # BOOTS row, repainted
        assert d.wait_for(lambda: d.text_has("> BOOTS FIX %dG" % (_gear_price("boots", 2) // 2)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("boots", 2) // 2)
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(15) == (2 | (100 << 8)), d.r.variable(15)
        assert d.text_has("BOUGHT!"), d.rows()
        print("gear OK: worn rubber FIXes at half price")
        board_goto(d, BOARD_UMBRELLA)  # UMBRELLA row
        assert d.wait_for(lambda: d.text_has("> UMBRELLA %dG" % _gear_price("umbrella", 2)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("umbrella", 2))
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(16) == (2 | (100 << 8)), d.r.variable(16)
        assert d.text_has("UMBRELLA MAX"), d.rows()
        print("gear OK: cloth umbrella replaces wooden (tier 2 @100%)")
        board_goto(d, BOARD_LANTERN)  # LANTERN row
        assert d.wait_for(lambda: d.text_has("> LANTERN %dG" % _gear_price("lantern", 2)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("lantern", 2))
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert (d.r.variable(14) & 0x18) == 0x10, d.r.variable(14)
        assert d.text_has("LANTERN MAX"), d.rows()
        print("gear OK: oil lamp replaces candle (tier 2, MAX row)")
        # Walk DESOLATE ROAD to the desolate merchant (tier 3): east
        # along row 7 from the town merchant, then into the town
        # signpost (5,7) for the voyage board.
        _poke_provisions(d, 80)
        board_goto(d, BOARD_LEAVE)
        assert d.wait_for(lambda: d.text_has("> LEAVE"), ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        for _ in range(5):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        open_board_go(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_SWAMP, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("gear OK: reached desolate")
        # Desolate merchant (4,16): up from (5,17), then left-bump.
        _settle_overworld(d)
        d.press("up", settle=14)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 16), st
        d.press("left", settle=14)  # bump the merchant: shop opens
        wait_shop(d)
        assert d.wait_for(lambda: d.text_has("SUPPLY"), ticks=300), d.rows()
        # Tier-3 rows: leather + mithril replace; oil is already max.
        board_goto(d, BOARD_BOOTS)  # BOOTS row
        assert d.wait_for(lambda: d.text_has("> BOOTS %dG" % _gear_price("boots", 3)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("boots", 3))
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(15) == (3 | (100 << 8)), d.r.variable(15)
        assert d.text_has("BOOTS MAX"), d.rows()
        print("gear OK: leather boots replace rubber (tier 3 @100%)")
        _poke_slot(d, 15, 3, 50)
        board_goto(d, BOARD_PROV)  # repaint
        board_goto(d, BOARD_BOOTS)  # BOOTS row, repainted
        assert d.wait_for(lambda: d.text_has("> BOOTS FIX %dG" % (_gear_price("boots", 3) // 2)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("boots", 3) // 2)
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(15) == (3 | (100 << 8)), d.r.variable(15)
        assert d.text_has("BOUGHT!"), d.rows()
        print("gear OK: worn leather FIXes at half price")
        board_goto(d, BOARD_UMBRELLA)  # UMBRELLA row
        assert d.wait_for(lambda: d.text_has("> UMBRELLA %dG" % _gear_price("umbrella", 3)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("umbrella", 3))
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(16) == (3 | (100 << 8)), d.r.variable(16)
        assert d.text_has("UMBRELLA MAX"), d.rows()
        print("gear OK: mithril umbrella replaces cloth (tier 3 @100%)")
        _poke_lantern(d, 2, 80)
        board_goto(d, BOARD_LANTERN)  # LANTERN row: oil wore down
        oil_fix = _gear_price("lantern", 2) // 2
        assert d.wait_for(lambda: d.text_has("LANTERN FIX %dG" % oil_fix), ticks=200), d.rows()
        d.poke_gold(oil_fix)
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert (d.r.variable(14) & 0x18) == 0x10, d.r.variable(14)
        assert (d.r.variable(14) >> 8) == 100, d.r.variable(14)
        assert d.text_has("LANTERN MAX"), d.rows()
        print("gear OK: worn oil FIXes at half price")
        # Leave and prove the HERO tab names all three max tiers.
        board_goto(d, BOARD_LEAVE)
        assert d.wait_for(lambda: d.text_has("> LEAVE"), ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        _hero_open(d)
        assert _hero_row(d, "BOOTS")[9:16] == "LEATHER", d.rows()
        assert _hero_row(d, "UMBRELLA")[9:16] == "MITHRIL", d.rows()
        lantern_row = _hero_row(d, "LANTERN")
        assert lantern_row[9:12] == "OIL", d.rows()
        print("gear OK: HERO tab lists material names + durability")
        d.press("b", settle=20)  # close quick screen
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
    finally:
        d.close()
    # Boot shave per tier: boots shave the rolled marker distance
    # (5-12, floored at 3), not the trip total. Deterministic: poke
    # the travel stream, sleep once (safe sleeps draw nothing before
    # dawn's marker roll), and mirror the ROM's xorshift + masked
    # rejection + shift-table shave exactly.
    assert _boots_shave_marker(1, 100) == _expect_shave(1, 100), "cloth"
    print("gear OK: cloth shaves the marker roll")
    assert _boots_shave_marker(2, 100) == _expect_shave(2, 100), "rubber"
    print("gear OK: rubber shaves the marker roll")
    assert _boots_shave_marker(3, 100) == _expect_shave(3, 100), "leather"
    print("gear OK: leather shaves the marker roll")
    assert _boots_shave_marker(1, 0) == _expect_shave(1, 0), "worn"
    print("gear OK: 0% boots shave nothing")


def _xs_step(x):
    """One xorshift16 step, mirroring the ROM's travel stream."""
    x ^= (x << 7) & 0xFFFF
    x &= 0xFFFF
    x ^= (x >> 9)
    x &= 0xFFFF
    x ^= (x << 8) & 0xFFFF
    return x & 0xFFFF


_SHAVE_SEED = 0x1234


def _expect_shave(tier, dur):
    """Mirror of dawn's marker roll + travel_boots_shave_banked for
    _SHAVE_SEED on the field road (range 10-18): masked rejection
    sampling (span 9 over mask 15 redraws on 9+), proportional
    shift-table shave, marker floor 3."""
    x = _xs_step(_SHAVE_SEED)
    r = x & 15
    while r >= 9:
        x = _xs_step(x)
        r = x & 15
    roll = 10 + r
    if dur == 0:
        shave = 0  # worn pair: inactive, shaves nothing
    elif tier == 0:
        shave = roll >> 2  # legacy bits shave quarters
    else:
        tdef = _gear_json()["boots"][tier - 1]
        a = tdef["shave_a"]
        b = tdef.get("shave_b")
        shave = roll >> a
        if b is not None:
            shave = shave + (roll >> b)
        if roll > 0 and shave >= roll:
            shave = roll - 1
    m = roll - shave
    return m if m >= 3 else 3


def _boots_shave_marker(tier, dur):
    """Fresh session: stage one boot tier, boot to the first camp,
    poke the travel stream, sleep once WITHOUT marching out (the
    march-out B would burn ticks off the rolled marker before the
    read).  Returns the dawn-rolled marker distance."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _poke_slot(d, 15, tier, dur)
        _poke_u16(d, "g_travel_rng", _SHAVE_SEED)
        d.tick(2)
        assert _idle_cursor(d) is not None, d.rows()
        d.press("a", settle=30)  # SLEEP, no march-out after
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
        assert not is_marching(d), d.rows()
        d.press("a", settle=12)  # dismiss WAKE, morning menu holds
        return tbyte(d, "g_travel_mdist")
    finally:
        d.close()


def _poke_slot(d, vid, tier, dur):
    """Stage a tiered gear slot directly (vid 15 = boots, 16 =
    umbrella): lo byte tier, hi byte durability 0-100."""
    import struct
    paddr = d.r.state + OFF_VARIABLES + 2 * (vid - 1)
    raw = struct.pack("<h", tier | (dur << 8))
    d.pb.memory[paddr] = raw[0]
    d.pb.memory[paddr + 1] = raw[1]
    d.tick(2)


def _poke_lantern(d, tier, dur):
    """Stage the lantern directly: ownership bit + tier bits 3-4 +
    hi-byte durability in variable 14."""
    import struct
    paddr = d.r.state + OFF_VARIABLES + 2 * (14 - 1)
    raw = struct.pack("<h", 0x04 | (tier << 3) | (dur << 8))
    d.pb.memory[paddr] = raw[0]
    d.pb.memory[paddr + 1] = raw[1]
    d.tick(2)


def _force_weather(d, w):
    """Pin ambient weather w, latched (stay 5, shifts maxed) so the
    next burned days cannot leave it."""
    s_route = d.r.sym.wram("s_route")
    d.pb.memory[d.r.sym.wram("g_travel_weather")] = w
    d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
    d.pb.memory[s_route + _SROUTE_STAY + w] = 5
    d.tick(2)


def test_gear_wear():
    """Durability per sleep-day (SLEEP camp, forced CLEAR): cloth boots
    lose 4/day, rubber 2/day; worn wooden umbrella pays the full rain
    tax (wrate rises); unlit rough nights ambush (seeded); a 4% candle
    guards its last sleep then drains to 0%; candles blow out in the
    rain (mixed outcomes) while oil lamps never do."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        max_hp = d.r.hero()["max_hp"]
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)

        # 1. Wear rates: cloth -4/sleep-day, rubber -2/sleep-day.
        # Safe sleeps never ambush, so no seed needed; forced CLEAR.
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 1, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        raw = struct.pack("<h", 50)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        assert camp_sleep(d) == "dawned", d.rows()
        assert (d.r.variable(15) >> 8) == 100 - _gear_wear("boots", 1), d.r.variable(15)
        print("wear OK: cloth boots 100 -> %d after one sleep-day" % (100 - _gear_wear("boots", 1)))
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 2, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        assert camp_sleep(d) == "dawned", d.rows()
        assert (d.r.variable(15) >> 8) == 100 - _gear_wear("boots", 2), d.r.variable(15)
        print("wear OK: rubber boots 100 -> %d after one sleep-day" % (100 - _gear_wear("boots", 2)))

        # 2. Umbrella tiers in the rain: cloth erases the +1 tax,
        # wooden ceil-halves it (pays in full), a worn slot pays it
        # too.  No march needed: the forecast peek bakes the live
        # rate, but only on repaint, so nudge the cursor (invalidates)
        # first.
        _stage_checkpoint(d)
        _force_weather(d, 1)
        _poke_slot(d, 16, 2, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.press("up", settle=12)  # cycle cursor: repaint + peek
        d.tick(4)
        cloth_rate = tbyte(d, "g_travel_wrate")
        _poke_slot(d, 16, 1, 100)
        d.press("up", settle=12)  # repaint + peek again
        d.tick(4)
        wooden_rate = tbyte(d, "g_travel_wrate")
        _poke_slot(d, 16, 1, 0)
        d.press("up", settle=12)  # repaint + peek again
        d.tick(4)
        worn_rate = tbyte(d, "g_travel_wrate")
        assert cloth_rate == 4, (cloth_rate,)
        assert wooden_rate == 5 and worn_rate == 5, (wooden_rate, worn_rate)
        print("wear OK: rain rate cloth 4, wooden 5, worn 5")

        # 3. Worn lantern guards nothing: unlit rough nights ambush
        # again, while a 4% candle still guards the rough sleep that
        # drains it to 0%. Seeded travel stream, one draw per sleep
        # (no blowout check without rain; the ambush roll decides).
        saw_fight = False
        ambush_seed = None
        for seed in range(1, 50):
            res = _rough_sleep_seeded(d, 0, None, max_hp, raw, addr_prov, seed)
            if res == "ambush":
                saw_fight = True
                ambush_seed = seed
                d.press("a", settle=30)  # open the staged fight
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
                assert win_fight(d), "rough ambush lost?"
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)  # dismiss loot
                break
            assert res == "quiet", (seed, d.rows())
        assert saw_fight and ambush_seed is not None, "worn lantern never ambushed?"
        print("wear OK: 0% lantern rough-sleeps ambush again")
        res = _rough_sleep_seeded(d, 0, (1, 4), max_hp, raw, addr_prov,
                                  (ambush_seed * 1231) & 0x7FFF)
        assert res == "quiet", (res, d.rows())
        assert (d.r.variable(14) >> 8) == 0, d.r.variable(14)
        print("wear OK: 4% candle guards its last rough sleep then drains to 0%")

        # 4. Candles blow out in the rain (mixed outcomes across
        # seeds); oil lamps never do (same seeds, zero fights).
        blew_out = stayed_lit = False
        for seed in range(1, 30):
            if blew_out and stayed_lit:
                break
            res = _rough_sleep_seeded(d, 1, (1, 100), max_hp, raw, addr_prov, seed)
            if res == "ambush":
                blew_out = True
                d.press("a", settle=30)  # open the staged fight
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
                assert win_fight(d), "blowout ambush lost?"
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=12)
            else:
                assert res == "quiet", (seed, res, d.rows())
                stayed_lit = True
        assert blew_out and stayed_lit, (blew_out, stayed_lit)
        print("wear OK: candle blows out in rain sometimes, holds others")
        for seed in range(1, 31):
            res = _rough_sleep_seeded(d, 1, (2, 100), max_hp, raw, addr_prov, seed)
            assert res == "quiet", (seed, res, d.rows())
        print("wear OK: oil lamp never blows out (30 seeds, zero fights)")
        # Clear-weather control: the same candle never blows out when
        # it is not raining (blowout is rain-specific, and a lit camp
        # never ambushes).
        for seed in range(1, 31):
            res = _rough_sleep_seeded(d, 0, (1, 100), max_hp, raw, addr_prov, seed)
            assert res == "quiet", (seed, res, d.rows())
        print("wear OK: candle holds every clear rough sleep (30 seeds, zero fights)")
    finally:
        d.close()


def _rough_sleep_seeded(d, weather, lantern, max_hp, raw, addr_prov, seed):
    """Stage a camp, force `weather`, sleep safe once (unlit: safe
    sleeps never ambush), stage the lantern (None = unlit campsite,
    else (tier, dur)), march out, then poke the clock to nightfall,
    disarm road staging (pool + ruins) and poke the travel stream to
    `seed` so the next micro-step rough-sleeps deterministically.
    Returns 'ambush' (FIGHT staged), 'quiet' (WAKE, dismissed,
    marching), or 'fainted'."""
    _stage_checkpoint(d)
    _force_weather(d, weather)
    d.poke_php(max_hp)
    d.pb.memory[addr_prov] = raw[0]
    d.pb.memory[addr_prov + 1] = raw[1]
    _fq, _, _, _ = _foot_offsets(d)
    d.pb.memory[_fq] = 0  # silence the pool up front: the march-out
    d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0  # and any
    d.tick(2)  # marching must stay deterministic from here on
    assert camp_sleep(d) == "dawned", d.rows()  # safe sleep, march out
    if lantern is None:
        _poke_variable(d, 14, 0)
    else:
        _poke_lantern(d, lantern[0], lantern[1])
    d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 10
    d.pb.memory[d.r.sym.wram("g_travel_tick")] = 15
    _poke_u16(d, "g_travel_rng", seed)
    d.tick(2)
    # Nightfall opens the choice menu (no message yet): MAKE CAMP
    # sleeps rough on the spot.
    assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN."), ticks=300), d.rows()
    menu_goto(d, 1)  # MAKE CAMP
    d.press("a", settle=20)  # sleep rough
    if d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=200):
        return "ambush"
    assert d.wait_for(lambda: tbyte(d, "g_travel_msg") != 0, ticks=200), d.rows()
    if tbyte(d, "g_travel_msg") == 11:
        return "fainted"
    d.press("a", settle=12)  # dismiss WAKE
    return "quiet"
def _fog_follow_delta(lantern_var14):
    """Fresh journey: force the pool to [wrong_sign] on every step,
    latch FOG, stage the lantern (None = unlit campsite), walk to the
    event and FOLLOW with a forced-success risk roll.  Returns the
    trip-length delta: fog adds +2 lost ticks unless a lit lantern
    cancels the navigation extra (delays cost ticks now, never steps)."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        idx = _event_index("wrong_sign")
        s_route = d.r.sym.wram("s_route")
        _fq, _fn, _fe, _fw = _foot_offsets(d)
        d.pb.memory[_fq] = 255
        d.pb.memory[_fn] = 1
        d.pb.memory[_fe] = idx
        d.pb.memory[_fw] = 100
        _poke_provisions(d, 50)
        if lantern_var14 is not None:
            _poke_variable(d, 14, lantern_var14)
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 7
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.pb.memory[s_route + _SROUTE_STAY + 7] = 5
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.tick(2)
        # Re-stage a camp hold so the wait below starts marching.
        _stage_checkpoint(d)
        ev = _wait_staged_event(d)
        assert ev == idx, (ev, d.rows())
        assert d.wait_for(lambda: d.text_has("SIGN LOOKS WRONG"),
                          ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("FOLLOW"), ticks=200), d.rows()
        tick0 = tbyte(d, "g_travel_tick")
        _poke_u16(d, "g_rng_state", 1)  # forced success (risk 50)
        d.press("a", settle=30)  # FOLLOW
        assert d.wait_for(lambda: d.text_has("WRONG WAY!"),
                          ticks=300), d.rows()
        delta = (tbyte(d, "g_travel_tick") - tick0) & 0xFF
        d.press("a", settle=20)  # dismiss
        return delta
    finally:
        d.close()


def test_gear_fog():
    """Fog navigation cancel needs a lit lantern: oil and legacy flat
    bits hold the shortcut at +2 lost ticks in fog, while a spent or
    missing lantern eats the full +4."""
    assert _fog_follow_delta(4 | (2 << 3) | (100 << 8)) == 2, "oil"
    print("fog OK: oil lamp cancels the fog extra (+2 ticks)")
    assert _fog_follow_delta(4) == 2, "legacy"
    print("fog OK: legacy lantern cancels the fog extra (+2 ticks)")
    assert _fog_follow_delta(4 | (1 << 3) | 0) == 4, "worn"
    print("fog OK: spent lantern eats the fog extra (+4 ticks)")
    assert _fog_follow_delta(None) == 4, "unlit"
    print("fog OK: unlit camp eats the fog extra (+4 ticks)")


def _hero_open(d):
    """Open the quick screen on the HERO tab (GEAR % visible)."""
    d.press("start", settle=20)
    assert d.wait_for(lambda: d.screen() == SCREEN_ITEM, ticks=300), d.screen()
    for _ in range(6):
        if d.text_has("GEAR %"):
            return
        d.press("right", settle=20)
    assert d.text_has("GEAR %"), d.rows()


def _hero_row(d, label):
    """HERO value row for a gear label (BOOTS/UMBRELLA/LANTERN)."""
    rows = [r for r in d.rows() if r.startswith(label)]
    assert len(rows) == 1, d.rows()
    return rows[0]


def _hero_repaint(d):
    """Force a HERO repaint after staging (tab away and back)."""
    d.press("left", settle=20)
    d.press("right", settle=20)
    assert d.wait_for(lambda: d.text_has("GEAR %"), ticks=300), d.rows()


def test_gear_hero():
    """HERO gear rows: material name + right-aligned durability per
    slot, staged directly (renderer test; buy flows live in
    test_gear).  Covers every tier name, the unowned row, sub-100
    padding, a spent slot, and staged-garbage clamps."""
    d = D()
    try:
        boot_to_overworld(d)
        # Fresh pack: every slot unowned.
        _hero_open(d)
        for label in ("BOOTS", "UMBRELLA", "LANTERN"):
            assert "-----" in _hero_row(d, label), d.rows()
        print("hero OK: fresh pack shows ----- rows")
        # Tier 1 boots at full: name left, 100 flush right.
        _poke_slot(d, 15, 1, 100)
        _hero_repaint(d)
        row = _hero_row(d, "BOOTS")
        assert row[9:14] == "CLOTH" and row[17:20] == "100", d.rows()
        print("hero OK: CLOTH 100")
        # Tier 2 at 85: two-digit durability right-aligns.
        _poke_slot(d, 15, 2, 85)
        _hero_repaint(d)
        row = _hero_row(d, "BOOTS")
        assert row[9:15] == "RUBBER" and row[17:20] == " 85", d.rows()
        print("hero OK: RUBBER  85")
        # Tier 1 umbrella, single-digit durability.
        _poke_slot(d, 16, 1, 7)
        _hero_repaint(d)
        row = _hero_row(d, "UMBRELLA")
        assert row[9:15] == "WOODEN" and row[17:20] == "  7", d.rows()
        print("hero OK: WOODEN   7")
        # Boundary candle, then a spent oil lamp (name, never -----).
        _poke_lantern(d, 1, 4)
        _hero_repaint(d)
        row = _hero_row(d, "LANTERN")
        assert row[9:15] == "CANDLE" and row[17:20] == "  4", d.rows()
        print("hero OK: CANDLE   4")
        _poke_lantern(d, 2, 0)
        _hero_repaint(d)
        row = _hero_row(d, "LANTERN")
        assert row[9:12] == "OIL" and row[17:20] == "  0", d.rows()
        assert "-----" not in row, d.rows()
        print("hero OK: OIL   0 stays named when spent")
        # Staged lantern tier 3 clamps to OIL (bank-11 rule).
        _poke_lantern(d, 3, 100)
        _hero_repaint(d)
        row = _hero_row(d, "LANTERN")
        assert row[9:12] == "OIL" and row[17:20] == "100", d.rows()
        print("hero OK: staged lantern tier 3 reads as OIL")
        # Negative staged boots: tier bits survive (LEATHER), durability
        # reads 0 -- a spent item, not an unowned slot.
        _poke_variable(d, 15, -1)
        _hero_repaint(d)
        row = _hero_row(d, "BOOTS")
        assert row[9:16] == "LEATHER" and row[17:20] == "  0", d.rows()
        assert "-----" not in row, d.rows()
        print("hero OK: negative staged boots read as spent LEATHER")
    finally:
        d.close()


def test_gear_broke():
    """Breakage: wearing a slot to 0% removes it outright (tier and
    ownership bit clear, HERO reads -----) and latches a trip bit; the
    arrival popup names every broken slot, and the next merchant
    re-buys rather than FIXes."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        # Stage a near-dead kit across all three slots: the march out
        # burns all three to zero on an early step (cloth 4, wooden 3,
        # candle 4).
        _poke_slot(d, 15, 1, 4)
        _poke_slot(d, 16, 1, 3)
        _poke_variable(d, 14, 0x03 | 0x04 | (1 << 3) | (4 << 8))
        _poke_provisions(d, 99)
        d.poke_php(d.r.hero()["max_hp"])
        # March on: burn days until all slots break, then keep
        # marching to the destination, watching for the popup.
        broke_seen = False
        for _ in range(600):
            if d.text_has("YOUR BOOTS BROKE!"):
                assert d.text_has("YOUR UMBRELLA BROKE!"), d.rows()
                assert d.text_has("YOUR LANTERN BROKE!"), d.rows()
                assert d.text_has("DESTINATION!"), d.rows()
                assert d.screen() == SCREEN_JOURNEY, d.screen()
                broke_seen = True
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "broke leg: fight lost?"
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                           ticks=600)
                d.press("a", settle=20)
            elif d.screen() == SCREEN_JOURNEY:
                if _idle_cursor(d) is not None:
                    assert camp_sleep(d) == "dawned", d.rows()
                    continue
                if d.text_has("AMBUSH!"):
                    d.press("a", settle=30)
                elif d.text_has("TRAVELER NEEDS"):
                    d.press("down", settle=12)
                    d.press("a", settle=20)
                    d.wait_for(lambda: d.text_has("YOU WALK ON."),
                               ticks=300)
                    d.press("a", settle=20)
                elif d.text_has("explore them?"):
                    d.press("down", settle=12)
                    d.press("a", settle=20)
                    d.wait_for(lambda: d.text_has("YOU WALK ON."),
                               ticks=300)
                    d.press("a", settle=20)
                else:
                    if is_marching(d) and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
                        d.tick(20)
                    elif d.text_has(">") or d.text_has("[A]"):
                        d.press("a", settle=20)
                    elif _painted_message(d):
                        d.press("a", settle=20)
                    else:
                        d.tick(15)
            else:
                d.tick(30)
        assert broke_seen, "broke popup never staged"
        print("broke OK: arrival popup names broken boots + umbrella + lantern")
        # Removal is already visible mid-trip: tiers and ownership
        # bits are gone, HERO-equivalent state reads unowned.
        assert d.r.variable(15) == 0, d.r.variable(15)
        assert d.r.variable(16) == 0, d.r.variable(16)
        assert _gear_var(d) == 0, _gear_var(d)
        assert tbyte(d, "g_travel_broken") == 0x07, tbyte(d, "g_travel_broken")
        print("broke OK: 0% slots removed outright (tier + bit cleared)")
        # Dismiss lands immediately in town (no 16-32 frame ghost march).
        d.press("a", settle=4)
        assert d.screen() == SCREEN_OVERWORLD, (d.screen(), d.rows())
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("broke OK: dismissed popup arrives in town immediately")
        _hero_open(d)
        assert "-----" in _hero_row(d, "BOOTS"), d.rows()
        assert "-----" in _hero_row(d, "UMBRELLA"), d.rows()
        assert "-----" in _hero_row(d, "LANTERN"), d.rows()
        d.press("b", settle=20)  # close quick screen
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        # The town merchant sells tier 2: re-buy boots fresh.
        d.press("right", settle=14)  # (3,7), facing the merchant below
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (3, 7), st
        d.press("down", settle=14)  # bump the merchant: shop opens
        wait_shop(d)
        assert d.wait_for(lambda: d.text_has("SUPPLY"), ticks=300), d.rows()
        board_goto(d, BOARD_BOOTS)  # BOOTS row
        assert d.wait_for(lambda: d.text_has("> BOOTS %dG" % _gear_price("boots", 2)),
                          ticks=200), d.rows()
        d.poke_gold(_gear_price("boots", 2))
        d.press("a", settle=20)
        assert d.gold() == 0, d.gold()
        assert d.r.variable(15) == (2 | (100 << 8)), d.r.variable(15)
        assert (_gear_var(d) & 0x01) != 0, _gear_var(d)
        assert d.text_has("BOUGHT!"), d.rows()
        print("broke OK: town board re-sells broken boots (tier 2)")
    finally:
        d.close()
    # Lantern-only breakage: preserves boots bit (0x01), compacts onto
    # row 10 under DESTINATION!, and faint (SAFE/ROBBED) beats breakage.
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 1, 100)
        _poke_variable(d, 14, 0x01 | 0x04 | (1 << 3) | (4 << 8))
        _poke_provisions(d, 99)
        d.poke_php(d.r.hero()["max_hp"])
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0  # silence the pool: deterministic arrival
        _poke_u16(d, "g_travel_rng", 1)
        d.tick(2)
        assert camp_sleep(d) == "dawned", d.rows()
        assert _gear_var(d) == 0x01, _gear_var(d)
        assert tbyte(d, "g_travel_broken") == 0x04, tbyte(d, "g_travel_broken")
        d.press("a", settle=12)
        # Step to arrival with only lantern broken: row 10 holds the line.
        # Disarm the scripted ruins offer first: with one marker left it
        # would stage instead of arriving.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_mcount")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_MARCHING
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.press("b", settle=20)
        assert d.wait_for(lambda: d.text_has("YOUR LANTERN BROKE!"),
                          ticks=300), d.rows()
        rows = d.rows()
        assert rows[9].startswith("DESTINATION!"), rows
        assert rows[10].startswith("YOUR LANTERN BROKE!"), rows
        assert rows[11].strip() == "" and rows[12].strip() == "", rows
        d.press("a", settle=4)
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        print("broke OK: lantern-only breakage preserves boots bit & compacts row 10")
    finally:
        d.close()
    for rng_seed, label in ((0x0002, "SAFE"), (0x0010, "ROBBED")):
        d = D()
        try:
            boot_to_journey(d)
            select_foot(d)
            _stage_checkpoint(d)
            _force_weather(d, 0)
            _poke_provisions(d, 0)
            d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 1
            d.pb.memory[d.r.sym.wram("g_travel_broken")] = 0x01
            _poke_u16(d, "g_rng_state", rng_seed)
            d.tick(2)
            d.press("a", settle=30)  # SLEEP: dry day 2 faints
            assert d.wait_for(lambda: d.text_has("YOU FAINT..."),
                              ticks=300), d.rows()
            assert tbyte(d, "g_travel_broken") == 0, tbyte(d, "g_travel_broken")
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                              ticks=600), d.screen()
            assert not d.text_has("BROKE!"), d.rows()
            print("broke OK: %s faint beats breakage" % label)
        finally:
            d.close()


def test_gear_fix():
    """FIX re-buy: a worn tier-1 pair restores to 100 at half price
    while at/above half durability, full price below (prices from
    gear/*.json, the same source the ROM tables compile from).  Max
    tiers FIX at their own board (town/desolate legs of
    test_gear)."""
    import struct
    full = _gear_price("boots", 1)
    d = D()
    try:
        boot_to_merchant(d)
        d.press("down", settle=20)  # bump the merchant: shop opens
        wait_shop(d)
        assert d.wait_for(lambda: d.text_has("SUPPLY"), ticks=300), d.rows()
        paddr = d.r.state + OFF_VARIABLES + 2 * (15 - 1)
        for dur, expected_price in ((99, full // 2), (50, full // 2),
                                    (49, full), (0, full)):
            raw = struct.pack("<h", 1 | (dur << 8))
            d.pb.memory[paddr] = raw[0]
            d.pb.memory[paddr + 1] = raw[1]
            d.tick(2)
            board_goto(d, BOARD_PROV)  # repaint on cursor move
            board_goto(d, BOARD_BOOTS)  # BOOTS row, repainted
            assert d.wait_for(lambda p=expected_price: d.text_has("> BOOTS FIX %dG" % p),
                              ticks=200), (dur, expected_price, d.rows())
            d.poke_gold(expected_price)
            d.press("a", settle=20)
            assert d.gold() == 0, (dur, d.gold())
            assert d.r.variable(15) == (1 | (100 << 8)), (dur, d.r.variable(15))
            assert d.text_has("BOUGHT!"), (dur, d.rows())
            print("gear-fix OK: %d%% cloth restored for %dG" % (dur, expected_price))
        d.press("a", settle=20)  # fresh tier 1: MAX, re-press is OWNED
        assert d.text_has("OWNED!"), d.rows()
        print("gear-fix OK: fresh cloth re-press reports OWNED")
    finally:
        d.close()


def test_shop_limits():
    """Board + shop guards: board attrs zeroed on entry; the merchant
    shop refuses a broke purse with NEED GOLD, clamps quantity to
    1..affordable, and reports FULL on a full stockroom without
    charging. LEAVE backs out unmoved."""
    d = D()
    try:
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        # First-entry attribute map is zeroed outside chrome slots:
        # overworld attrs must not leak under board text.
        assert d.row_attrs(0) == [0] * 20, d.row_attrs(0)
        assert d.row_attrs(1) == [0] * 5 + [1] * 4 + [0] * 6 + [1] * 4 + [0], d.row_attrs(1)
        assert d.row_attrs(15) == [0] * 20, d.row_attrs(15)
        assert d.row_attrs(16) == [0] * 20, d.row_attrs(16)
        # Row 7: signpost pole (col 2, slot 1), FORECAST (cols 8-11, slot 1),
        # 5-day weather forecast icons (cols 12-16, slot 1), cols 17-19 blank.
        exp_r7 = [0, 0, 1, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0]
        assert d.row_attrs(7) == exp_r7, d.row_attrs(7)
        # Row 8: pole (col 2), DANGER (cols 8-10), compiled skulls (0..4, cols 12..15).
        danger = d.pb.memory[d.r.sym.wram("s_route") + _foot_base(d) + _SMETHOD["danger"]]
        exp_r8 = [0, 0, 1, 0, 0, 0, 0, 0, 1, 1, 1, 0] + [1] * danger + [0] * (8 - danger)
        assert d.row_attrs(8) == exp_r8, (danger, d.row_attrs(8))
        # Rows 10-12: pole + [START] TRAVEL rounded box chrome.
        assert d.row_attrs(10) == [0, 0, 1, 0, 0, 0] + [1] * 13 + [0], d.row_attrs(10)
        assert d.row_attrs(11) == [0, 0, 1, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0], d.row_attrs(11)
        assert d.row_attrs(12) == [0, 0, 1, 0, 0, 0] + [1] * 13 + [0], d.row_attrs(12)
        # Row 17: red heart at col 1 (slot 5), supplies bag (slot 1).
        r17 = d.row_attrs(17)
        assert r17[0] == 0 and r17[1] == 5, r17
        print("limits OK: board attrs zeroed on entry (chrome & icons slotted)")
        # Merchant shop guards: broke purse, quantity clamps, full pack.
        d.press("b", settle=20)  # leave the board
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("right", settle=20)
        d.press("right", settle=20)
        d.press("down", settle=20)  # bump the merchant: shop opens
        wait_shop(d)
        d.poke_gold(0)
        assert d.gold() == 0, d.gold()
        board_goto(d, BOARD_PROV)
        d.press("a", settle=20)  # broke: NEED GOLD, nothing moves
        assert d.wait_for(lambda: d.text_has("NEED GOLD!"),
                          ticks=300), d.rows()
        assert d.gold() == 0, d.gold()
        assert d.prov() == 4, d.prov()  # lean demo start, untouched by refusal
        print("limits OK: broke purse refused")
        for _ in range(5):
            d.press("right", settle=12)  # clamp: never above <1> while broke
        assert d.wait_for(lambda: d.text_has("<1>"), ticks=200), d.rows()
        assert not d.text_has("<2>"), d.rows()
        d.press("left", settle=12)  # floor holds at 1
        assert d.wait_for(lambda: d.text_has("<1>"), ticks=200), d.rows()
        print("limits OK: quantity floors at 1 with no gold")
        d.poke_gold(100)
        _price = d.pb.memory[d.r.sym.wram("s_route") + _SROUTE["provisions_price"]]
        _cap = 100 // _price  # clamp: 100G at the route price
        for _ in range(99):
            d.press("right", settle=10)
        assert d.wait_for(lambda: d.text_has("<%d>" % _cap), ticks=300), d.rows()
        d.press("right", settle=12)
        assert d.text_has("<%d>" % _cap), d.rows()
        print("limits OK: quantity caps at affordable (%d)" % _cap)
        _poke_provisions(d, 99)  # full stockroom: FULL, uncharged
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.text_has("FULL!"), ticks=300), d.rows()
        assert d.gold() == 100, d.gold()
        assert d.prov() == 99, d.prov()
        print("limits OK: full stockroom refuses without charging")
        board_goto(d, BOARD_LEAVE)
        assert d.wait_for(lambda: d.text_has("> LEAVE"), ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (3, 7), st
        print("limits OK: left unmoved")
    finally:
        d.close()


def test_wx_forecast():
    """Forecast-strip exactness: peek the 4 coming days, then sleep
    through 3 camp nights (pool silenced, ruins disarmed, belly full
    so no starve/merchant staging) and compare each dawned day in
    order. Sleeps draw no weather stream (dawn owns the single draw
    per day), so player actions can't reshuffle the forecast. The
    act-1 road never rolls snow, so every leg camps by day. Burns
    are counted by the trip tally, so march timing can never smear
    two days into one assert."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _poke_provisions(d, 50)
        d.poke_php(d.r.hero()["max_hp"])
        d.tick(2)
        pred = _travel_future(d)  # days 2-5 (dawn 1 already rolled)
        assert len(pred) == 4, pred
        seen = []
        trip0 = d.trip_days()
        # Short road (2 camps): extend the trip so 3 sleeps fit.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        for _ in range(3):
            assert _march_to_camp(d), d.rows()
            assert camp_sleep(d) == "dawned", d.rows()
            seen.append(tbyte(d, "g_travel_weather"))
            assert d.trip_days() == trip0 + len(seen), (trip0, d.trip_days(), seen)
        assert seen == pred[0:3], (seen, pred, d.rows())
        assert d.trip_days() == trip0 + 3, d.trip_days()
        assert d.day() == 180, d.day()  # global frozen mid-trip
        print("forecast OK: 3 burned days matched the peek %s" % (pred[0:3],))
    finally:
        d.close()


def _board_row(d, prefix):
    for r in d.rows():
        if r.startswith(prefix):
            return r
    assert False, (prefix, d.rows())


def test_board_forecast():
    """Signpost voyage overview (chapter-1 road, no shop rows):
    - DESTINATION header shows the road name on row 1
    - DAYS/NEED/HAVE/BURN + NEXT forecast icons + DANGER
    - route strip preview (rows 10-11 match the staged strip cells)
      with marker dots on row 12 (start col 2, camps, flag col 17)
    - reopening on the same map+day replays the identical forecast
      (3 consecutive opens), while advancing DAY changes it
    - gear + SNOW doubling visibly update DAYS/NEED/BURN on the board
    - GO continues g_travel_wxrng 1:1 while seeding g_travel_rng freshly
      from rng_next(), so the first 4 marched days match NEXT exactly."""
    import json
    import struct
    d = D()
    try:
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        rows = d.rows()
        assert "TRAVEL" in rows[1], rows
        assert "TO: VILLAGE" in rows[3], rows
        assert "BY: FOOT" in rows[4], rows
        # Selector arrow (VRAM 195) right after VILLAGE (col 17) and FOOT (col 14).
        assert d.pb.memory[0x9800 + 3 * 32 + 17] == 195, rows[3]
        assert d.pb.memory[0x9800 + 4 * 32 + 14] == 195, rows[4]
        # Row 6: est_days digit at col 8, DAYS chrome (198+6..7) at 9..10,
        # burn digit at col 12, bag/DAY chrome at 13..15.
        days = int(rows[6][8])
        burn = int(rows[6][12])
        assert days == 2, (days, rows)  # act1 authored estimate
        need = tbyte(d, "g_travel_left")
        # Row 17 status bar carries HP, GOLD, and PROV.
        assert "%dG" % d.gold() in rows[17], rows[17]
        assert str(d.prov()) in rows[17][11:], rows[17]
        # No shop rows on the signpost board (merchant owns those).
        assert not d.text_has("PROV"), d.rows()
        assert not d.text_has("BOOTS"), d.rows()
        assert not d.text_has("UMBRELLA"), d.rows()
        # Forecast ids straight from WRAM staging + VRAM tilemap icons on row 7 cols 12..19:
        # always shows a 5-day weather forecast (cols 12..16; cols 17..19 blank).
        fut = d.r.sym.wram("g_travel_wx_future")
        wx_ids = [d.pb.memory[fut + i] for i in range(5)]
        assert all(0 <= w <= 7 for w in wx_ids), (wx_ids, rows)
        expected_tiles = [208 + (38 if w in (0, 3) else 39) for w in wx_ids] + [0] * 3
        vram_row7 = [d.pb.memory[0x9800 + 7 * 32 + 12 + i] for i in range(8)]
        assert vram_row7 == expected_tiles, (vram_row7, expected_tiles, wx_ids)
        # DANGER skulls (tile 58 -> VRAM 166) on row 8 cols 12-15: compiled
        # TravelMethod.danger (0..4; field_to_village_act1 = 1).
        danger = d.pb.memory[d.r.sym.wram("s_route") + _foot_base(d) + _SMETHOD["danger"]]
        assert danger == 1, danger
        skulls = [d.pb.memory[0x9800 + 8 * 32 + 12 + i] for i in range(5)]
        assert skulls == [166] * danger + [0] * (5 - danger), skulls
        # [START] pill (VRAM 178..180) + TRAVEL inside rounded box on row 11.
        start_pill = [d.pb.memory[0x9800 + 11 * 32 + 7 + i] for i in range(3)]
        assert start_pill == [178, 179, 180], start_pill
        assert "TRAVEL" in rows[11], rows[11]
        print("board OK: mockup layout, 5 forecast icons, %d skulls, START pill" % (danger,))
        # Switching FOOT -> CARRIAGE shows INSTANT 250G and clears row 7 icons
        # & row 8 skulls; returning to FOOT restores them.
        board_set_method(d, BOARD_CARRIAGE)
        assert d.wait_for(lambda: d.text_has("INSTANT 250G"), ticks=120), d.rows()
        assert [d.pb.memory[0x9800 + 7 * 32 + 12 + i] for i in range(8)] == [0] * 8
        assert [d.pb.memory[0x9800 + 8 * 32 + 12 + i] for i in range(5)] == [0] * 5
        board_set_method(d, BOARD_WALK)
        assert [d.pb.memory[0x9800 + 7 * 32 + 12 + i] for i in range(8)] == expected_tiles
        assert [d.pb.memory[0x9800 + 8 * 32 + 12 + i] for i in range(5)] == [166] * danger + [0] * (5 - danger)
        # Flexible multi-destination cycling on TO: poke 2 routes into the
        # board's route list and verify RIGHT/LEFT cycles destination + skulls.
        br_addr = d.r.sym.wram("g_travel_board_routes")
        d.pb.memory[br_addr] = 2      # field_to_village_act1 (VILLAGE, 2 days, 1 skull)
        d.pb.memory[br_addr + 1] = 3  # town_to_desolate (SWAMP, 3 days, 4 skulls)
        d.pb.memory[d.r.sym.wram("g_travel_board_route_count")] = 2
        d.pb.memory[d.r.sym.wram("g_travel_board_route_idx")] = 0
        board_goto(d, BOARD_DEST)
        d.press("right", settle=20)
        assert d.wait_for(lambda: d.text_has("TO: SWAMP"), ticks=120), d.rows()
        assert int(d.rows()[6][8]) == 3, d.rows()[6]
        assert d.row_attrs(7)[12:17] == [1] * 5 and d.row_attrs(7)[17:20] == [0] * 3, d.row_attrs(7)
        assert [d.pb.memory[0x9800 + 8 * 32 + 12 + i] for i in range(5)] == [166, 166, 166, 166, 0]
        d.press("left", settle=20)
        assert d.wait_for(lambda: d.text_has("TO: VILLAGE"), ticks=120), d.rows()
        assert [d.pb.memory[0x9800 + 8 * 32 + 12 + i] for i in range(5)] == [166, 0, 0, 0, 0]
        d.pb.memory[d.r.sym.wram("g_travel_board_route_count")] = 1
        print("board OK: multi-destination TO: cycling VILLAGE <-> SWAMP")
        order = ["clear", "rain", "storm", "heat", "cold", "wind", "snow", "fog"]
        names = [order[w] for w in wx_ids[:4]]
        # Host-side expectation from the route JSON (no gear at boot:
        # rate = per-day + weather tax).
        route = json.load(open("journeys/routes/field_to_village_act1.json"))
        base = route["supply"]["provisions_per_day"]

        def rate(wname):
            return base + route["weather"][wname]["provisions"]

        assert burn == rate(names[0]), (burn, names, rows)
        mode = max(route["weather"], key=lambda k: route["weather"][k]["weight"])
        if days <= 4:
            assert need == sum(rate(n) for n in names[:days]), \
                (need, names, mode, rows)
        else:
            assert need == sum(rate(n) for n in names) + (days - 4) * rate(mode), \
                (need, names, mode, rows)
        print("board OK: NEED ~%d; BURN %d/D; chrome tiles %s" %
              (need, burn, vram_row7[:days]))
        # Reopening on the same map and day replays the identical
        # forecast (three consecutive reads); changing DAY yields a
        # different forecast, and restoring DAY restores the original.
        d.press("b", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("a", settle=20)  # bump the signpost again
        wait_board(d)
        fut2 = [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                for i in range(5)]
        assert fut2 == wx_ids, (fut2, wx_ids)
        d.press("b", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("a", settle=20)  # third open, same map and day
        wait_board(d)
        fut3 = [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                for i in range(5)]
        assert fut3 == wx_ids, (fut3, wx_ids)
        print("board OK: 3 consecutive opens replay the same forecast")
        day_addr = d.r.state + OFF_VARIABLES + 2 * (10 - 1)  # VARIABLE_ID_DAY
        d.press("b", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.pb.memory[day_addr], d.pb.memory[day_addr + 1] = struct.pack("<h", 177)
        d.press("a", settle=20)
        wait_board(d)
        fut_day177 = [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                      for i in range(5)]
        assert fut_day177 != wx_ids, (fut_day177, wx_ids)
        d.press("b", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.pb.memory[day_addr], d.pb.memory[day_addr + 1] = struct.pack("<h", 180)
        d.press("a", settle=20)
        wait_board(d)
        assert [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                for i in range(5)] == wx_ids
        print("board OK: reopen stable on day 180, shifts on day 177")
        # Live gear update + snow double-burn on the board (staged in
        # WRAM, then restored before GO): boots never shave est_days
        # (DAYS stays 2), cloth umbrella drops rain tax to 0,
        # SNOW doubles day NEED.
        _poke_slot(d, 15, 1, 100)  # cloth boots
        _poke_slot(d, 16, 2, 100)  # cloth umbrella
        board_set_method(d, BOARD_CARRIAGE)  # force repaint via method toggle
        board_set_method(d, BOARD_WALK)
        days_gear = int(d.rows()[6][8])
        need_gear = tbyte(d, "g_travel_left")
        assert days_gear == 2, (days_gear, d.rows())
        assert need_gear <= need, (need_gear, need, d.rows())
        # Cloth umbrella erases the rain tax visibly: force an
        # all-rain forecast and compare NEED with and without it.
        s_route = d.r.sym.wram("s_route")
        rain_saved = [d.pb.memory[s_route + _SROUTE_W + i] for i in range(8)]
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 1 else 0
        board_set_method(d, BOARD_CARRIAGE)
        board_set_method(d, BOARD_WALK)
        rain_need_umb = tbyte(d, "g_travel_left")
        _poke_slot(d, 16, 0, 0)  # drop the umbrella
        board_set_method(d, BOARD_CARRIAGE)
        board_set_method(d, BOARD_WALK)
        rain_need_bare = tbyte(d, "g_travel_left")
        assert rain_need_umb == 2 * 4, (rain_need_umb, d.rows())
        assert rain_need_bare == 2 * 5, (rain_need_bare, d.rows())
        print("board OK: cloth umbrella erases rain tax in NEED (%d vs %d)" %
              (rain_need_umb, rain_need_bare))
        _poke_slot(d, 16, 2, 100)  # restore cloth umbrella
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = rain_saved[i]
        saved_weights = [d.pb.memory[s_route + _SROUTE_W + i] for i in range(8)]
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0  # SNOW=100
        d.pb.memory[d.r.sym.wram("g_travel_wxrng")] = 0x1234 & 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_wxrng") + 1] = 0x1234 >> 8
        board_set_method(d, BOARD_CARRIAGE)
        board_set_method(d, BOARD_WALK)
        snow_need = tbyte(d, "g_travel_left")
        snow_burn = int(d.rows()[6][12])
        exp_snow = rate("snow")
        assert snow_burn == exp_snow, (snow_burn, exp_snow, d.rows())
        assert snow_need == 2 * 2 * exp_snow, (snow_need, exp_snow, d.rows())
        # Data-driven forecast count: est_days = 5 renders 5 weather icons
        # on row 7 cols 12-16 (past 4!).
        est_addr = s_route + _SROUTE["est_days"]
        est_saved = d.pb.memory[est_addr]
        d.pb.memory[est_addr] = 5
        board_set_method(d, BOARD_CARRIAGE)
        board_set_method(d, BOARD_WALK)
        assert d.row_attrs(7)[12:17] == [1] * 5 and d.row_attrs(7)[17:20] == [0] * 3, d.row_attrs(7)
        d.pb.memory[est_addr] = est_saved
        board_set_method(d, BOARD_CARRIAGE)
        board_set_method(d, BOARD_WALK)
        print("board OK: gear keeps DAYS 2, NEED %d->%d; SNOW doubles NEED (%d); 5-day forecast OK" %
              (need, need_gear, snow_need))
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = saved_weights[i]
        _poke_slot(d, 15, 0, 0)
        _poke_slot(d, 16, 0, 0)
        d.press("b", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("a", settle=20)
        wait_board(d)
        # Sleep 3 days at marker camps (pool silenced, ruins IGNORED
        # so nothing else burns): each sleep burns exactly one day at
        # the forecasted rate, and the days match NEXT 1:1. (Start dawn
        # plus 3 sleep-dawns fill the 4-ring exactly; a 4th sleep
        # would overwrite day 1.)  Stock up first: the demo boots
        # near-empty and three forecast days burn ~9.
        _poke_provisions(d, 50)
        wx_addr = d.r.sym.wram("g_travel_wxrng")
        rng_addr = d.r.sym.wram("g_travel_rng")
        board_wxrng = d.pb.memory[wx_addr] | (d.pb.memory[wx_addr + 1] << 8)
        day0 = d.day()
        prov0 = d.prov()
        board_go_walk(d)
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.tick(2)
        # g_travel_rng must be seeded independently from rng_next() on GO,
        # not frozen to the board weather seed.
        trip_rng = d.pb.memory[rng_addr] | (d.pb.memory[rng_addr + 1] << 8)
        assert trip_rng != 0 and trip_rng != board_wxrng, \
            (hex(trip_rng), hex(board_wxrng))
        # Short road (2 camps): extend so 3 sleeps fit.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        march_out(d)
        for _ in range(3):
            assert _march_to_camp(d), d.rows()
            assert camp_sleep(d) == "dawned", d.rows()
        d.tick(3)  # let the burn's writes land before reading
        hist = d.r.sym.wram("g_travel_wx_hist")
        seen = [d.pb.memory[hist + i] for i in range(4)]
        assert seen[0:3] == wx_ids[0:3], (seen, wx_ids, names)
        assert d.trip_days() == 3, d.trip_days()  # trip tally counts up
        assert d.day() == day0, (day0, d.day())  # global settles at arrival
        assert d.prov() == prov0 - sum(rate(n) for n in names[0:3]), \
            (prov0, d.prov(), names)
        # Even on the final leg (g_travel_left == 1), row 17 stamps all
        # 5 forecast icons (today + all 4 future slots).
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 1
        d.press("down", settle=12)  # trigger repaint
        assert d.wait_for(lambda: all(d.pb.memory[0x9800 + 17 * 32 + 15 + k] in (246, 247)
                                      for k in range(5)), ticks=120), \
            [d.pb.memory[0x9800 + 17 * 32 + 15 + k] for k in range(5)]
        print("board OK: first 3 days match NEXT %s, -%d prov (independent g_travel_rng)" %
              (" ".join(n.upper() for n in names[0:3]), prov0 - d.prov()))
    finally:
        d.close()


def test_starve():
    """Starving on the tick road: a dry march stages a starving
    ambush (seeded first tick); two dry camp sleeps faint (never a
    game over); a fed march under a forced share pool never stages
    a battle, and declines are free."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        max_hp = d.r.hero()["max_hp"]
        # 1. Deterministic dry-step ambush: sleep dry once (day 1
        # starving, no faint yet), then seed the travel stream so the
        # starving ambush roll hits on a marching micro-step.
        _force_starve_ambush(d)
        d.poke_php(max_hp)
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d), "starve ambush not won?"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        d.press("a", settle=20)  # dismiss loot
        print("starve OK: dry step stages an ambush")
        # 2. A second consecutive dry sleep faints: pin one dry day
        # in, sleep dry once more, apply the faint, journey ends.
        # (Marching dry between the sleeps would feed the hero via
        # victory loot and reset the streak, so the streak is pinned
        # directly -- the march itself is covered by part 1.)
        d.close()
        d = D()
        boot_to_journey(d)
        select_foot(d)
        import struct
        addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 0)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        assert d.prov() == 0, d.prov()
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 1
        assert camp_sleep(d) == "fainted", d.rows()
        assert d.text_has("YOU FAINT") or d.text_has("KOBOLDS TOOK YOU"), d.rows()
        d.press("a", settle=30)  # apply the faint outcome
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=600)
        assert tbyte(d, "g_travel_active") == 0, d.rows()
        print("starve OK: second dry sleep faints, journey abandoned")
        # 3. Fed march, forced share pool: decline everything, march a
        # whole leg, never see a battle, purse untouched by declines.
        d.close()
        d = D()
        boot_to_journey(d)
        select_foot(d)
        _force_pool(d, "stranded_merchant")
        _poke_provisions(d, 100)
        gold0 = d.gold()
        saw_camp = False
        for _ in range(500):
            assert d.screen() != SCREEN_BATTLE, "fed march staged a battle!"
            if d.screen() != SCREEN_JOURNEY:
                break  # arrival
            msg = tbyte(d, "g_travel_msg")
            ev = tbyte(d, "g_travel_event")
            if msg != 0:
                d.press("a", settle=12)
                continue
            if ev != 0xFF:
                if d.text_has("[A] FIGHT"):
                    assert False, "fed march staged a fight!"
                d.tick(8)
                if d.text_has("[A] FIGHT"):
                    assert False, "fed march staged a fight!"
                d.press("down", settle=10)  # LEAVE the shares
                d.press("a", settle=16)
                continue
            if _idle_cursor(d) is not None:
                saw_camp = True
                assert camp_sleep(d) == "dawned", d.rows()
                continue
            d.tick(6)
        assert saw_camp or d.screen() != SCREEN_JOURNEY, d.rows()
        assert d.gold() == gold0, (gold0, d.gold())
        print("starve OK: fed march declines shares free, no battles")
    finally:
        d.close()


def _walk_ruins_to(d, tx, ty):
    """Greedy corridor walk inside the ruins (enemies stationary)."""
    for _ in range(150):
        st = d.scene()
        if (st["player_x"], st["player_y"]) == (tx, ty):
            return True
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), "ruins fight lost?"
            assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                              ticks=600)
            continue
        x, y = st["player_x"], st["player_y"]
        if x < tx:
            d.press("right", settle=14)
        elif x > tx:
            d.press("left", settle=14)
        elif y < ty:
            d.press("down", settle=14)
        elif y > ty:
            d.press("up", settle=14)
        else:
            return True
    return False


def _dismiss_dialogue(d):
    for _ in range(12):
        if d.screen() == SCREEN_OVERWORLD:
            break
        d.press("a", settle=30)
        d.tick(30)
    assert d.screen() == SCREEN_OVERWORLD, "dialogue did not close"


def _drain_to_idle(d):
    """Dismiss any staged journey view back to the camp IDLE (auto-walk
    only runs on IDLE, so a leftover message would stall the march
    forever).  Unlisted choice prompts are DECLINED via opt2
    (down + A: IGNORE / DECLINE / LEAVE keeps state closest to
    untouched); result lines are A-dismissed.  A staged FIGHT is a
    caller bug: fail loudly."""
    for _ in range(8):
        if _idle_cursor(d) is not None:
            return True
        assert not d.text_has("[A] FIGHT"), d.rows()
        d.press("down", settle=12)  # opt2 (decline/ignore/leave); no-op on messages
        d.press("a", settle=20)     # confirm the choice (or dismiss a message)
        for _ in range(4):
            if _idle_cursor(d) is not None:
                break
            if _painted_message(d):
                d.press("a", settle=20)  # dismiss the result line
            else:
                d.tick(10)  # paint settling; never blind-confirm
    return _idle_cursor(d) is not None


def _settle_paint(d, ticks=60):
    """Blind settle for staged-view paint.  Deliberately performs NO
    state reads: polling rows() during the paint window disturbs it
    (4/4 clean paints with zero reads vs flaky partial rows with
    polling), and a stability wait can alias slow game frames as
    "done".  Only call off-IDLE (staged event/message: the auto-walk
    is paused and nothing auto-dismisses), never on a bare IDLE where
    ticks advance the road."""
    d.tick(ticks)


def _painted_message(d):
    """True when a dismissable result line (not a choice prompt) is on
    screen.  Walker fallbacks may A-dismiss these blindly; a blind A
    on an unpainted *choice* would confirm its default (e.g. EXPLORE
    instead of IGNORE), so unpainted stages must be waited out."""
    return (d.text_has("YOU ") or d.text_has("HE PAYS") or
            d.text_has("EMPTY PURSE") or d.text_has("LOOT!") or
            d.text_has("OLD RELIC"))


def _journey_until_ruins(d, ignore_first):
    """Walk one journey; returns 'explored' once the ruins prompt is
    confirmed with EXPLORE, 'ignored' after an IGNORE, 'town' on
    arrival without any ruins prompt (caller reboots and retries)."""
    for _ in range(60):
        st = d.scene()
        if st["scene_id"] == SCENE_ACT2_PORT_TOWN:
            return "town"
        sc = d.screen()
        if sc == SCREEN_BATTLE:
            assert win_fight(d)
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=20)
            continue
        if sc != SCREEN_JOURNEY:
            return "overworld?"
        if d.text_has("AMBUSH!"):
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                              ticks=600), "no battle"
            assert win_fight(d), "ambush lost?"
            assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                              ticks=600)
            d.press("a", settle=20)
        elif d.text_has("explore them?"):
            if ignore_first:
                day0 = d.day()
                gold0 = d.gold()
                total0 = d.total_steps()
                d.press("down", settle=12)  # toggle to IGNORE
                assert d.wait_for(lambda: d.text_has("EXPLORE>IGNORE"),
                                  ticks=200), d.rows()
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                  ticks=300), d.rows()
                assert d.gold() == gold0, (d.gold(), gold0)
                d.press("a", settle=20)
                assert d.day() == day0, (d.day(), day0)
                assert d.total_steps() == total0, d.total_steps()
                print("ignore OK: no reward, no day burn, schedule kept")
                return "ignored"
            day0 = d.day()
            assert d.text_has(">EXPLORE"), d.rows()
            d.press("a", settle=30)  # EXPLORE
            assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                              ticks=600), "no ruins map (screen=%d)" % d.screen()
            st = d.scene()
            assert st["scene_id"] == SCENE_DUNGEON_EAGLE_ROOM_1, st
            assert d.day() == day0, "entry must not burn days"
            print("explore OK: eagle room 1, day untouched (%d)" % day0)
            return "explored"
        elif d.text_has("TRAVELER NEEDS"):
            d.press("a", settle=20)  # help
            d.wait_for(lambda: d.text_has("YOU SHARE"), ticks=300)
            d.press("a", settle=20)
        else:
            if _idle_cursor(d) is not None:
                assert camp_sleep(d) == "dawned", d.rows()
                continue
            elif d.text_has(">") or d.text_has("[A]"):
                d.press("a", settle=20)  # painted choice: opt1
            elif _painted_message(d):
                d.press("a", settle=20)  # painted message: dismiss
            else:
                d.tick(15)  # unpainted stage: wait, never blind-confirm
    return "timeout"


def _unforce_pool(d):
    """Silence the running journey's foot pool (frequency 0) so a
    finishing walk is quiet. Ruins offers (own pin) can still stage;
    callers that want those decline them explicitly."""
    _fq, _, _, _ = _foot_offsets(d)
    d.pb.memory[_fq] = 0
    d.tick(2)


def _finish_trip(d):
    _unforce_pool(d)
    for _ in range(600):
        st = d.scene()
        if st["scene_id"] == SCENE_ACT2_PORT_TOWN:
            break
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d)
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=20)
        elif d.screen() == SCREEN_JOURNEY:
            if d.text_has("AMBUSH!"):
                d.press("a", settle=30)
            elif d.text_has("explore them?"):
                d.press("down", settle=12)  # IGNORE the ruins detour
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."), ticks=300)
                d.press("a", settle=20)
            elif d.text_has("TRAVELER NEEDS"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."), ticks=300)
                d.press("a", settle=20)
            else:
                if _idle_cursor(d) is not None:
                    assert camp_sleep(d) == "dawned", d.rows()
                    continue
                elif is_marching(d) and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
                    d.tick(20)  # auto-marching between checkpoints
                elif d.text_has(">") or d.text_has("[A]"):
                    d.press("a", settle=20)  # painted choice: opt1
                elif _painted_message(d):
                    d.press("a", settle=20)  # painted message: dismiss
                else:
                    d.tick(15)
        else:
            d.tick(30)
    st = d.scene()
    assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st


def _march_to_camp(d, max_iters=1500):
    """March until stopped at a marker camp, resolving everything
    inline (battles won, choices declined including ruins IGNORE,
    messages dismissed). Returns True at the camp, False on arrival."""
    for _ in range(max_iters):
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), d.rows()
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=12)
            continue
        if d.screen() != SCREEN_JOURNEY:
            return False
        msg = tbyte(d, "g_travel_msg")
        ev = tbyte(d, "g_travel_event")
        if msg != 0:
            d.press("a", settle=12)
            continue
        if ev != 0xFF:
            if ev == 0xFE:
                d.press("a", settle=12)
                continue
            if d.text_has("[A] FIGHT"):
                d.press("a", settle=20)
                continue
            d.tick(8)  # let a fresh staging paint before deciding
            if d.text_has("[A] FIGHT"):
                d.press("a", settle=20)
                continue
            d.press("down", settle=10)  # decline, keep the schedule
            d.press("a", settle=16)
            continue
        if _idle_cursor(d) is not None:
            return True
        d.tick(6)
    return False


def _force_pool(d, name):
    """Force the running journey's foot pool to a single event on
    every step (frequency 255, weight 100). WRAM poke: no rebuild,
    persists for the journey (s_route loads once at GO)."""
    idx = _event_index(name)
    _fq, _fn, _fe, _fw = _foot_offsets(d)
    d.pb.memory[_fq] = 255
    d.pb.memory[_fn] = 1
    d.pb.memory[_fe] = idx
    d.pb.memory[_fw] = 100
    d.tick(2)


def _march_until_text(d, texts, max_iters=400):
    """March toward arrival until one of `texts` paints. Anything else
    staged along the way is resolved inline (battles fought and won,
    unwanted choices declined, camps slept, messages dismissed).
    Returns the match, 'ARRIVED', or None. Paint is settled before
    declining so a fresh staging is never blind-confirmed."""
    for _ in range(max_iters):
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), d.rows()
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=12)
            continue
        if d.screen() != SCREEN_JOURNEY:
            return "ARRIVED"
        for t in texts:
            if d.text_has(t):
                return t
        msg = tbyte(d, "g_travel_msg")
        ev = tbyte(d, "g_travel_event")
        if msg != 0:
            d.press("a", settle=12)
            continue
        if ev != 0xFF:
            if ev == 0xFE:
                d.press("a", settle=12)
                continue
            if d.text_has("[A] FIGHT"):
                d.press("a", settle=20)
                continue
            # Choice prompt: a fresh staging may still be painting
            # (partial row reads); settle, re-check the targets, and
            # only then decline whatever is really there.
            d.tick(8)
            for t in texts:
                if d.text_has(t):
                    return t
            if d.text_has("[A] FIGHT"):
                d.press("a", settle=20)
                continue
            d.press("down", settle=10)  # decline, keep the schedule
            d.press("a", settle=16)
            continue
        if _idle_cursor(d) is not None:
            assert camp_sleep(d) == "dawned", d.rows()
            continue
        d.tick(6)
    return None


def _walk_until_scene(d, scene_id, label):
    """Walk a journey leg to arrival, sleeping at marker camps,
    fighting ambushes, and ignoring detours."""
    for _ in range(160):
        st = d.scene()
        if st["scene_id"] == scene_id:
            return st
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), "%s: fight lost?" % label
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=20)
        elif d.screen() == SCREEN_JOURNEY:
            if d.text_has("AMBUSH!"):
                d.press("a", settle=30)
            elif d.text_has("TRAVELER NEEDS"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."),
                           ticks=300)
                d.press("a", settle=20)
            elif d.text_has("explore them?"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."),
                           ticks=300)
                d.press("a", settle=20)
            else:
                if _idle_cursor(d) is not None:
                    assert camp_sleep(d) == "dawned", d.rows()
                    continue
                elif is_marching(d) and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
                    d.tick(20)  # auto-marching between checkpoints
                elif d.text_has(">") or d.text_has("[A]"):
                    d.press("a", settle=20)  # painted choice: opt1
                elif _painted_message(d):
                    d.press("a", settle=20)  # painted message: dismiss
                else:
                    d.tick(15)
        else:
            d.tick(30)
    st = d.scene()
    assert st["scene_id"] == scene_id, (label, st)
    return st



def _idle_cursor(d):
    """Menu cursor (camp, morning, or night choice), or None when
    marching or showing a message, event, or battle prompt."""
    if d.screen() != SCREEN_JOURNEY:
        return None
    if tbyte(d, "g_travel_msg") != 0:
        return None
    if tbyte(d, "g_travel_event") != 0xFF:
        return None
    if travel_phase(d) not in (PHASE_MORNING, PHASE_CAMP, PHASE_NIGHT_CHOICE):
        return None
    return tbyte(d, "g_travel_choice")



def camp_sleep(d):
    """SLEEP at a marker camp (or march out of a dawn menu): safe full
    heal, tallies the day's rations into the trip count at today's
    rate, dawns the next day, then marches out (MARCH row) so the
    caller resumes marching. At a dawn menu already (e.g., after a
    rough night on the road) there is nothing to sleep through:
    just march out. Returns 'dawned' (WAKE dismissed inline) or
    'fainted' (dry belly at the route starve limit: the FAINTED line
    is left showing for the caller to resolve). Runs at the camp menu (the arrival text
    is resolved by _march_to_camp on the way in); the WAKE text
    shows on the way out."""
    assert _idle_cursor(d) is not None, (d.screen(), d.rows())
    phase = travel_phase(d)
    if phase == PHASE_MORNING:
        march_out(d)
        return "dawned"
    if phase == PHASE_NIGHT_CHOICE:
        # Night menu open instead of a camp menu (e.g. nightfall
        # re-opened it after a night fight): MAKE CAMP sleeps rough,
        # then the shared WAKE path below takes over.
        menu_goto(d, 1)  # MAKE CAMP
    for _ in range(4):  # A can drop (edge-triggered); retry while idle
        if (tbyte(d, "g_travel_msg") != 0
                or d.screen() != SCREEN_JOURNEY
                or d.text_has("[A] FIGHT")):
            break
        d.press("a", settle=30)
    assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                      or d.text_has("YOU FAINT")
                      or d.text_has("KOBOLDS TOOK YOU")
                      or d.text_has("[A] FIGHT")
                      or d.screen() != SCREEN_JOURNEY, ticks=300), d.rows()
    if d.text_has("YOU FAINT") or d.text_has("KOBOLDS TOOK YOU"):
        return "fainted"
    if d.screen() != SCREEN_JOURNEY:
        return "arrived"
    if d.text_has("[A] FIGHT"):
        # A road ambush staged on the first march ticks after dawn
        # (staging clears WAKE): the sleep burned, the day dawned.
        return "dawned"
    d.press("a", settle=12)  # dismiss WAKE
    assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
    march_out(d)
    return "dawned"


def march_out(d):
    """March out of the morning menu (B), retrying dropped presses:
    edge-triggered input plus PyBoy timing can eat a press, and a
    missed march-out stalls every walker loop.  A 1-tick marker
    arrives (or camps) before the poll runs: leaving the journey
    screen or staging the camp text (MSG_CAMPED) counts too."""
    for _ in range(4):
        d.press("b", settle=16)
        if d.wait_for(lambda: is_marching(d)
                      or d.screen() != SCREEN_JOURNEY
                      or tbyte(d, "g_travel_msg") == MSG_CAMPED, ticks=120):
            return
    assert False, ("B never marched", d.rows())


def menu_goto(d, target):
    """Move the camp/morning menu cursor to `target` (camp 0-4, morning
    0-3), retrying dropped presses.  Always steps DOWN (forward with
    wrap): any target is reachable within one wrap no matter the menu
    size.  Edge-triggered input plus PyBoy timing can eat a press; the
    choice readback makes every navigation deterministic."""
    assert 0 <= target <= 4, target
    for _ in range(8):
        cur = travel_choice(d)
        if cur == target:
            return
        d.press("down", settle=12)
        assert d.wait_for(lambda: travel_choice(d) != cur,
                          ticks=120), (cur, target, d.rows())
    assert travel_choice(d) == target, (target, d.rows())

def _buy_provisions(d, n):
    """Buy up to n provisions on the voyage board (stays on the board).
    Clamps at affordable/full like the board does; a full pack reports
    FULL! instead of BOUGHT!."""
    board_goto(d, BOARD_PROV)
    for _ in range(n - 1):
        before = d.pb.memory[d.r.sym.wram("g_travel_qty")]
        d.press("right", settle=10)
        if d.pb.memory[d.r.sym.wram("g_travel_qty")] == before:
            break  # clamped (gold or full)
    d.press("a", settle=20)
    assert d.wait_for(lambda: d.text_has("BOUGHT!")
                      or d.text_has("FULL!"), ticks=300), d.rows()


def _buy_all_provisions(d):
    """Stock provisions on the voyage board (stays on the board)."""
    board_goto(d, BOARD_PROV)
    qty_addr = d.r.sym.wram("g_travel_qty")
    qty = d.pb.memory[qty_addr]
    for _ in range(100):
        d.press("right", settle=10)
        q2 = d.pb.memory[qty_addr]
        if q2 == qty:
            break
        qty = q2
    d.press("a", settle=20)
    assert d.wait_for(lambda: d.text_has("BOUGHT!")
                      or d.text_has("FULL!"), ticks=300), d.rows()


def _walk_leg_econ(d, scene_id, label):
    """Walk a journey leg on the honest economy: REST when hurt, HUNT
    when low, otherwise walk on.  Ignores choices, fights ambushes.
    Fails loudly on death: the loop must be survivable, not just the
    mechanics correct."""
    for _ in range(300):
        st = d.scene()
        if st["scene_id"] == scene_id:
            return st
        if d.screen() == 3:
            assert False, "%s: hero died on the road" % label
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), "%s: fight lost?" % label
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=20)
        elif d.screen() == SCREEN_JOURNEY:
            if d.text_has("AMBUSH!"):
                d.press("a", settle=30)
            elif d.text_has("TRAVELER NEEDS") or d.text_has("explore them?") or d.text_has("MERCHANT NEEDS"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."), ticks=300)
                d.press("a", settle=20)
            elif d.text_has("[A] CONTINUE") or d.text_has("[A] FIGHT"):
                d.press("a", settle=20)
            elif _idle_cursor(d) is not None:
                # Step 1: no roadside foraging or provision shop yet;
                # camps always SLEEP (full heal, day burns). A dry camp
                # faints: the caller names the leg for the message.
                # Hungry dawn: work the morning HUNT first (honest
                # play: +6 ticks, +3 progress, forage at a 2-prov
                # effort) so lean legs don't march dry into a faint.
                if (travel_phase(d) == PHASE_MORNING
                        and tbyte(d, "g_travel_tick") == 0
                        and tbyte(d, "g_travel_mdist") > 4
                        and 2 <= d.prov() <= 6):
                    menu_goto(d, 0)  # HUNT (chrome button box, once per hungry dawn)
                    d.press("a", settle=30)
                    assert d.wait_for(
                        lambda: d.text_has("YOU HUNT DEER.")
                        or d.text_has("INJURED WITH KNIFE!")
                        or d.text_has("[A] FIGHT")
                        or d.screen() == SCREEN_BATTLE, ticks=300), d.rows()
                    if d.text_has("[A] FIGHT"):
                        d.press("a", settle=30)  # enter the staged ambush
                        continue
                    d.press("a", settle=20)  # dismiss, menu persists
                    continue
                # Hunt while the outing fits the day: a safe camp
                # excursion is free food with no marker progress.
                while d.text_has("HUNT") and d.prov() < 20:
                    menu_goto(d, 1)
                    d.press("a", settle=20)
                    assert d.wait_for(lambda: d.text_has("YOU HUNT DEER."),
                                      ticks=300), d.rows()
                    d.press("a", settle=20)  # dismiss, menu persists
                res = camp_sleep(d)
                assert res == "dawned", (label, d.rows())
                continue
            elif is_marching(d) and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
                d.tick(20)  # auto-marching between checkpoints
            else:
                # Painted choice prompt: confirm opt1 like the suite's
                # walker; unpainted stage: wait, never blind-confirm
                # (an early A could EXPLORE ruins instead of sharing).
                if d.text_has(">") or d.text_has("[A]"):
                    d.press("a", settle=20)
                elif _painted_message(d):
                    d.press("a", settle=20)  # painted message: dismiss
                else:
                    d.tick(15)
        else:
            d.tick(30)
    st = d.scene()
    assert st["scene_id"] == scene_id, (label, st)
    return st


def _settle_overworld(d, ticks=600):
    """Wait for the arrival transition to land on the overworld and let
    the full redraw finish: _walk_leg_econ returns the instant the
    scene flips, but a press during the blank redraw frames is lost."""
    assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                      ticks=ticks), d.screen()
    d.tick(30)
    return d.scene()


def _poke_u16(d, name, val):
    import struct
    raw = struct.pack("<h", val)
    addr = d.r.sym.wram(name)
    d.pb.memory[addr] = raw[0]
    d.pb.memory[addr + 1] = raw[1]
    d.tick(2)


def _walk_to_merchant(d):
    """Walk until a merchant share prompt stages (forced pool: every
    step is one).  Arrival first means the pool is not forced.
    Never blind-confirms: an A on an unpainted choice would SHARE it
    (default opt1) and skew the caller's baselines, so unpainted
    stages are waited out, never pressed."""
    for _ in range(6):  # forced pool: the prompt lands within a leg
        r = _march_until_text(d, ["MERCHANT NEEDS"], max_iters=800)
        assert r != "ARRIVED", "arrived before shares"
        if r == "MERCHANT NEEDS":
            return
    assert False, d.rows()


def test_risk():
    """Every scenario shares 50/50 success/failure odds (foot pool
    forced at runtime to [stranded_merchant] @100%).  Both branches
    are pinned deterministically:
    the SHARE roll draws the shared xorshift stream, so staging
    g_rng_state = 1 lands success (next low byte 0x81) and
    g_rng_state = 0x100 lands failure (next low byte 0x40).  Effects
    (+12G vs nothing, -2 prov both) are asserted per branch."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _force_pool(d, "stranded_merchant")
        import struct
        addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 100)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        d.tick(2)
        # SUCCESS branch.
        _walk_to_merchant(d)
        _poke_u16(d, "g_rng_state", 1)
        gold0 = d.gold()
        food0 = d.prov()
        d.press("a", settle=20)  # SHARE
        assert d.wait_for(lambda: d.text_has("HE PAYS IN GOLD."),
                          ticks=120), d.rows()
        assert d.text_has("+12G"), d.rows()
        assert d.gold() == gold0 + 12, (gold0, d.gold())
        d.press("a", settle=20)  # dismiss
        assert d.prov() == max(0, food0 - 2), (food0, d.prov())
        # FAIL branch.
        _walk_to_merchant(d)
        _poke_u16(d, "g_rng_state", 0x100)
        gold0 = d.gold()
        food0 = d.prov()
        d.press("a", settle=20)  # SHARE
        assert d.wait_for(lambda: d.text_has("EMPTY PURSE."),
                          ticks=120), d.rows()
        assert d.gold() == gold0, (gold0, d.gold())
        d.press("a", settle=20)  # dismiss
        assert d.prov() == max(0, food0 - 2), (food0, d.prov())
        _finish_trip(d)
        print("risk OK: forced success (+12G) and forced fail (no gold)")
    finally:
        d.close()


def test_ruins():
    """Roadside ruins offer (shipped tuning, retries): EXPLORE enters
    the Eagle dungeon (room 1) with no day burn; walking out the
    south exit resumes the journey with no extra day (no boss kill);
    the trip still arrives."""
    d = None
    try:
        for _ in range(5):
            d = D()
            boot_to_journey(d)
            select_foot(d)
            res = _journey_until_ruins(d, False)
            print("ruins attempt -> %s" % res)
            if res == "explored":
                break
            d.close()
            d = None
        assert d is not None, "never rolled ruins in 5 boots?"
        day0 = d.day()
        # South exit of room 1 ((9,17) -> field) resumes the journey
        # (dungeon restored, no boss kill, no extra day).
        assert _walk_ruins_to(d, 9, 16), d.scene()
        d.press("down", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume (screen=%d)" % d.screen()
        assert d.day() == day0, (d.day(), day0)
        print("leave OK: south exit resumes with no boss kill, no extra day")
        _finish_trip(d)
        print("ruins trip OK")
    finally:
        if d is not None:
            d.close()


def test_ruins_ignore():
    """IGNORE on the ruins prompt (shipped tuning, retries like
    test_ruins): no detour, no day burn, schedule kept."""
    d = None
    try:
        for _ in range(5):
            d = D()
            boot_to_journey(d)
            select_foot(d)
            res = _journey_until_ruins(d, True)
            print("ruins-ignore attempt -> %s" % res)
            if res == "ignored":
                break
            d.close()
            d = None
        assert d is not None, "never rolled ruins in 5 boots?"
        _finish_trip(d)
        print("ruins-ignore trip OK")
    finally:
        if d is not None:
            d.close()


def _stage_checkpoint(d):
    """Hold the journey on a camp menu (poking g_travel_phase=PHASE_CAMP
    and keeping steps_left safe) so deterministic camp-action tests can
    exercise every HUNT/REST/STUDY branch without leaving the road."""
    d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_CAMP
    d.pb.memory[d.r.sym.wram("g_travel_march_tick")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
    d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
    d.pb.memory[d.r.sym.wram("g_travel_choice")] = 0
    d.tick(4)
    wait_idle(d)


def test_events():
    """Representative new choice mechanics (foot pools forced at
    runtime to single events): on the act-1 road the
    stranded merchant's SHARE path applies prov/gold effects with a
    delta line; on the act-2 road (chapter 2) the slime pack's FIGHT
    path dispatches the staged battle event and pays victory gold.
    Marching burns ticks, never days or provisions."""
    d = D()
    try:
        # SHARE path (act-1 road).
        boot_to_journey(d)
        select_foot(d)
        _poke_provisions(d, 50)  # camp sleep burns first; share needs a buffer
        _force_pool(d, "stranded_merchant")
        assert _march_until_text(d, ["MERCHANT NEEDS"]) == "MERCHANT NEEDS", d.rows()
        f0 = d.prov()
        gold0 = d.gold()
        day0 = d.day()
        assert d.text_has("> SHARE LEAVE"), d.rows()
        d.press("a", settle=30)  # SHARE
        # 50/50 risk branch: assert whichever outcome rolled.
        if d.wait_for(lambda: d.text_has("HE PAYS IN GOLD."), ticks=120):
            assert d.text_has("+12G"), d.rows()
            assert d.gold() == gold0 + 12, (gold0, d.gold())
            print("events SHARE OK (success branch): -2 prov, +12 gold")
        elif d.wait_for(lambda: d.text_has("EMPTY PURSE."), ticks=120):
            assert not d.text_has("+12G"), d.rows()
            assert d.gold() == gold0, (gold0, d.gold())
            print("events SHARE OK (fail branch): -2 prov, no gold")
        else:
            assert False, d.rows()
        assert d.text_has("-2P"), d.rows()
        assert d.prov() == f0 - 2, (f0, d.prov())  # share only
        assert d.day() == day0, (day0, d.day())  # march + share burn nothing
        d.press("a", settle=20)
        d.close()
        d = None
        # FIGHT path (act-2 road via chapter 2).
        d = D()
        boot_to_overworld(d)
        import struct
        addr = d.r.state + OFF_VARIABLES + 2 * (1 - 1)
        raw = struct.pack("<h", 2)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        d.tick(2)
        d.press("down")
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        open_board_go(d)
        select_foot(d)
        _force_pool(d, "powerful_enemy")
        assert d.total_steps() == 10, d.total_steps()
        assert _march_until_text(d, ["SLIME PACK LOOMS"]) == "SLIME PACK LOOMS", d.rows()
        gold0 = d.gold()
        day0 = d.day()
        trip0 = d.trip_days()
        assert d.text_has("> FIGHT FLEE"), d.rows()
        d.press("a", settle=30)  # FIGHT (opt1 default, no toggle)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), "no battle (screen=%d)" % d.screen()
        assert win_fight(d), "brigands not won"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume"
        assert d.text_has("+14G +1P LOOT!"), d.rows()
        assert d.gold() == gold0 + 14, (gold0, d.gold())
        assert d.trip_days() == trip0 + 1, d.trip_days()  # victory tallies
        assert d.day() == day0, (day0, d.day())  # global frozen mid-trip
        print("events FIGHT OK: staged battle won, +14G, +1 trip day")
        d.press("a", settle=20)
    finally:
        if d is not None:
            d.close()


_CHROME_BASE = 208  # UI_TILE_TRAVEL_CHROME_BASE (src/game/travel.h)
_MORNING_CURSORS = ((4, 12), (9, 12), (15, 12), (9, 15))  # HUNT/STUDY/RAID/MARCH


def chrome_tile(d, x, y):
    """Raw BG tile id at (x, y) (VBK 0 latch, no decode)."""
    d.pb.memory[0xFF4F] = 0
    return d.pb.memory[0x9800 + y * 32 + x]


def menu_open(d):
    """Dawn menu showing with nothing staged (dismissed)."""
    return travel_phase(d) == PHASE_MORNING and tbyte(d, "g_travel_msg") == 0


def chrome_cursor(d, want, ticks=300):
    """The WANT-th morning button highlights (base+8) while the other
    three rest (base+7): proves the chrome menu paints and the cursor
    follows the choice. Retries: WRAM choice leads VRAM paint by a
    frame or two, and a mid-paint sample reads half-old tiles."""
    for _ in range(ticks // 4 + 1):
        tiles = [chrome_tile(d, x, y) for x, y in _MORNING_CURSORS]
        if all(t == _CHROME_BASE + (8 if i == want else 7)
               for i, t in enumerate(tiles)):
            return
        d.tick(4)
    assert False, (want, tiles, d.rows())


def test_morning():
    """Dawn menu (HUNT/STUDY/RAID/MARCH chrome buttons): cursor
    cycles and wraps with the highlight following; HUNT spends 6
    ticks, advances 3, and forages (seeded clean); STUDY spends 4
    ticks and shortcuts the leg (seeded +2); RAID spends no ticks and
    suspends into the route's same-biome arena detour (edge exits
    gated on clearing 80%, +1 day burned on exit); MARCH (or B) resumes the march; an
    action past the day ticks fizzles into a forced rough sleep;
    the raid finale proves the gate (locked bump, full clear,
    walk-out resume)."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _poke_provisions(d, 100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0  # silence the road: deterministic menu math
        d.poke_php(d.r.hero()["max_hp"])
        # Sleep out of the opening camp: dismiss WAKE into the
        # morning menu (dawn opens it, dismiss repaints it).
        assert _idle_cursor(d) is not None, d.rows()
        d.press("a", settle=30)  # SLEEP
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        d.press("a", settle=12)  # dismiss
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)
        chrome_cursor(d, 0)
        menu_goto(d, 1)
        chrome_cursor(d, 1)
        menu_goto(d, 2)
        chrome_cursor(d, 2)
        menu_goto(d, 3)
        chrome_cursor(d, 3)
        menu_goto(d, 0)  # wraps
        chrome_cursor(d, 0)
        menu_goto(d, 3)  # wraps back
        chrome_cursor(d, 3)
        print("morning OK: chrome cursor cycles 0-3 with wrap")
        # HUNT: spend 6 ticks, advance 3, forage (seed 24 rolls clean).
        menu_goto(d, 0)  # back to HUNT
        chrome_cursor(d, 0)
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        _poke_provisions(d, 50)
        _poke_u16(d, "g_travel_rng", 24)
        d.tick(2)
        t0 = tbyte(d, "g_travel_tick")
        m0 = tbyte(d, "g_travel_mdist")
        f0 = d.prov()
        d.press('a', settle=30)  # HUNT
        d.tick(30)  # blind settle: polling rows() disturbs the paint window
        assert d.text_has('YOU HUNT DEER.'), d.rows()
        got = tbyte(d, "g_travel_amount")
        assert d.prov() == f0 + got - 2, (f0, d.prov(), got)
        assert tbyte(d, "g_travel_tick") == (t0 + 6) & 0xFF, (t0, d.rows())
        assert tbyte(d, "g_travel_mdist") == m0 - 3, (m0, d.rows())
        d.press("a", settle=12)  # dismiss, menu persists
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        assert not is_marching(d), "marched on its own!"
        print("morning OK: hunt +6 ticks, +3 progress, +%d prov (-2 cost)" % got)
        # STUDY: spend 4 ticks, shortcut the leg (seed 2 saves 2).
        assert travel_choice(d) == 0, travel_choice(d)  # cursor kept
        menu_goto(d, 1)
        chrome_cursor(d, 1)
        _poke_u16(d, "g_travel_rng", 2)
        d.tick(2)
        t0 = tbyte(d, "g_travel_tick")
        m0 = tbyte(d, "g_travel_mdist")
        d.press("a", settle=30)  # STUDY
        d.tick(30)  # blind settle, see above
        assert d.text_has("YOU STUDY MAP."), d.rows()
        assert tbyte(d, "g_travel_amount") == 2, tbyte(d, "g_travel_amount")
        assert tbyte(d, "g_travel_tick") == (t0 + 4) & 0xFF, (t0, d.rows())
        assert tbyte(d, "g_travel_mdist") == m0 - 2, (m0, d.rows())
        d.press("a", settle=12)
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        print("morning OK: study +4 ticks, -2 remaining")
        # MARCH resumes the march (cursor irrelevant afterwards).
        menu_goto(d, 3)
        chrome_cursor(d, 3)
        d.press("a", settle=20)
        assert d.wait_for(lambda: travel_phase(d) == PHASE_MARCHING, ticks=300), d.rows()
        print("morning OK: MARCH resumes the walk")
        # B anywhere in the menu also marches.
        d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_MORNING
        d.press("up", settle=12)  # repaint the poked menu state
        d.tick(20)
        march_out(d)
        print("morning OK: B marches out of the menu")
        # Night fizzle: an action past the day ticks sleeps rough
        # instead (seed 32 rolls 41 > 35: quiet under the new cut).
        d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_MORNING
        d.pb.memory[d.r.sym.wram("g_travel_choice")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 15
        menu_goto(d, 0)  # force an edge: repaints the poked menu state
        menu_goto(d, 1)  # STUDY
        chrome_cursor(d, 1)
        trip0 = d.trip_days()
        _poke_u16(d, "g_travel_rng", 32)
        d.tick(2)
        d.press("a", settle=30)  # STUDY into the night
        assert d.wait_for(lambda: tbyte(d, "g_travel_msg") != 0, ticks=300), d.rows()
        assert d.trip_days() == trip0 + 1, d.trip_days()  # rough night tallies
        d.press("a", settle=12)  # dismiss WAKE
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        print("morning OK: past-daylight action fizzles into rough sleep")
        # RAID finale: the way out is any map edge, gated on killing
        # 80% of the camp.  Enter, prove a locked edge holds with a
        # full camp, clear all three hostiles, walk out north.
        menu_goto(d, 2)
        chrome_cursor(d, 2)
        t0 = tbyte(d, "g_travel_tick")
        trip0 = d.trip_days()
        d.press("a", settle=30)  # RAID
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=600), d.rows()
        st = d.scene()
        assert st["scene_id"] == SCENE_ARENA_RUINS, st
        assert (st["player_x"], st["player_y"]) == (10, 15), st
        assert tbyte(d, "g_travel_in_ruins") == TRAVEL_DETOUR_RAID, tbyte(d, "g_travel_in_ruins")
        assert tbyte(d, "g_travel_tick") == t0, (t0, d.rows())  # entry spends no ticks
        assert d.trip_days() == trip0, d.trip_days()  # the day burns on exit, not entry
        s_route = d.r.sym.wram("s_route")
        want_music = d.pb.memory[s_route + _SROUTE["raid_music"]]
        assert want_music == _music_id("MUSIC_TOWN"), (want_music, d.rows())
        assert d.pb.memory[d.r.sym.wram("g_audio_current_track")] == want_music, \
            "raid keeps overworld track"
        print("morning OK: RAID detour to arena 51, no tick cost")
        # Locked edge: step south to (10,16) and bump the (10,17)
        # border with a full camp.  Stops cleanly like any normal wall
        # (no walk-in / push-back OAM motion), detour intact.
        d.press("down", settle=20)
        assert (d.scene()["player_x"], d.scene()["player_y"]) == (10, 16), d.scene()
        oam_y = d.r.sym.wram("shadow_OAM") + PLAYER_OAM_X - 1
        y0 = d.pb.memory[oam_y]
        d.pb.button_press("down")
        bump_ys = []
        for _ in range(16):
            d.tick(1)
            bump_ys.append(d.pb.memory[oam_y])
        d.pb.button_release("down")
        d.tick(6)
        assert all(y == y0 for y in bump_ys), (y0, bump_ys)
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (10, 16), st
        assert st["scene_id"] == SCENE_ARENA_RUINS, st
        assert tbyte(d, "g_travel_in_ruins") == TRAVEL_DETOUR_RAID, tbyte(d, "g_travel_in_ruins")
        print("morning OK: full camp holds the edge (solid stop, no bounce), raid intact")
        # Clear the camp: lawnmower the room, winning every bump.
        kills = 0
        waypoints = [(x, y) for y in range(15, 0, -1)
                     for x in (range(1, 19) if y % 2 == 0 else range(18, 0, -1))]
        waypoints = waypoints + list(reversed(waypoints))
        for (tx, ty) in waypoints:
            for _ in range(40):
                if d.screen() == SCREEN_BATTLE:
                    break
                st = d.scene()
                if (st["player_x"], st["player_y"]) == (tx, ty):
                    break
                x, y = st["player_x"], st["player_y"]
                if x < tx:
                    d.press("right", settle=10)
                elif x > tx:
                    d.press("left", settle=10)
                elif y < ty:
                    d.press("down", settle=10)
                else:
                    d.press("up", settle=10)
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "raid clear lost?"
                assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                                  ticks=600), d.rows()
                kills += 1
                if kills >= 3:
                    break
        assert kills >= 3, (kills, d.scene())
        print("morning OK: camp cleared (%d kills)" % kills)
        # Walk out the north edge: the cleared gate resumes the journey.
        for _ in range(80):
            if d.screen() == SCREEN_JOURNEY:
                break
            st = d.scene()
            if (st["player_x"], st["player_y"]) == (10, 1):
                d.press("up", settle=20)  # bump the (10,0) border
            elif st["player_x"] < 10:
                d.press("right", settle=14)
            elif st["player_x"] > 10:
                d.press("left", settle=14)
            else:
                d.press("up", settle=14)
        assert d.screen() == SCREEN_JOURNEY, d.scene()
        assert d.trip_days() == trip0 + 1, d.trip_days()  # exit burns the day
        assert travel_phase(d) == PHASE_MARCHING, travel_phase(d)
        print("morning OK: cleared edge resumes, +1 trip day")
    finally:
        d.close()


def test_raid_flee():
    """Fleeing an arena fight (world battle, unlike road ambushes): B
    with an empty combo shows FLED! and returns to the arena with the
    detour intact (no trip-day burn, no resume)."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _poke_provisions(d, 100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0  # silence the road: deterministic entry
        d.poke_php(d.r.hero()["max_hp"])
        assert _idle_cursor(d) is not None, d.rows()
        d.press("a", settle=30)  # camp SLEEP
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        d.press("a", settle=12)  # dismiss
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        menu_goto(d, 2)
        d.press("a", settle=30)  # RAID
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=600), d.rows()
        st = d.scene()
        assert st["scene_id"] == SCENE_ARENA_RUINS, st
        # Walk up to the bat's lane and hold still: the circling bat
        # bumps the hero within a patrol round (a bump on the way up
        # works just as well).
        for _ in range(30):
            st = d.scene()
            if d.screen() == SCREEN_BATTLE:
                break
            if (st["player_x"], st["player_y"]) == (10, 9):
                break
            d.press("up", settle=14)
        if d.screen() != SCREEN_BATTLE:
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600), d.rows()
        assert d.wait_for(lambda: d.text_has("TARGET "), ticks=600), d.rows()
        trip0 = d.trip_days()
        d.press("b", settle=30)  # empty combo: flee, not unselect
        assert d.wait_for(lambda: d.text_has("FLED!"), ticks=600), d.rows()
        d.press("a", settle=20)  # dismiss the fled result
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=600), \
            d.screen()
        st = d.scene()
        assert st["scene_id"] == SCENE_ARENA_RUINS, st
        assert tbyte(d, "g_travel_in_ruins") == TRAVEL_DETOUR_RAID, tbyte(d, "g_travel_in_ruins")
        assert d.trip_days() == trip0, d.trip_days()  # flee burns no day
        print("raid-flee OK: FLED! returns to the arena, detour intact")
        # Walk the north border, bumping it: every bump re-checks the
        # gate.  Walk-up patrols are won (counted); the gate opens iff
        # the camp falls, so either the journey resumes with +1 trip
        # day, or the raid is still intact with kills < 3.
        kills = 0
        bumped = False
        for _ in range(60):
            if d.screen() == SCREEN_JOURNEY:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "walk-up lost?"
                assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                                  ticks=600), d.rows()
                kills += 1
                continue
            st = d.scene()
            if st["player_y"] <= 1:
                d.press("up", settle=14)  # bump the (x,0) border
                bumped = True
            elif st["player_x"] < 10:
                d.press("right", settle=14)
            elif st["player_x"] > 10:
                d.press("left", settle=14)
            else:
                d.press("up", settle=14)
        if d.screen() == SCREEN_JOURNEY:
            assert kills >= 3, (kills, d.scene())
            assert d.trip_days() == trip0 + 1, d.trip_days()
            assert travel_phase(d) == PHASE_MARCHING, travel_phase(d)
            print("raid-flee OK: cleared edge resumes, +1 trip day")
        else:
            assert bumped, d.scene()
            assert d.screen() == SCREEN_OVERWORLD, d.screen()
            assert d.scene()["scene_id"] == SCENE_ARENA_RUINS, d.scene()
            assert tbyte(d, "g_travel_in_ruins") == TRAVEL_DETOUR_RAID, tbyte(d, "g_travel_in_ruins")
            assert kills < 3, (kills, d.scene())
            print("raid-flee OK: gate holds with %d kills" % kills)
    finally:
        d.close()


def test_night():
    """Nightfall choice: the march stops with THE SUN IS DOWN and
    the remaining marker hours; PRESS ON marches through the dark
    (a seeded ~44%-per-tick ambush roll stages FIGHT, quiet rolls
    keep marching); B anywhere makes camp rough instead."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _poke_provisions(d, 100)
        d.poke_gold(100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0  # silence the pool: deterministic nights
        d.poke_php(d.r.hero()["max_hp"])
        assert camp_sleep(d) == "dawned", d.rows()
        # March into the night: the menu opens with PRESS ON default
        # and the exact remaining marker hours.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 14
        d.tick(2)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN.") and d.text_has("17 MORE HOURS."), ticks=600), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)
        assert travel_phase(d) == PHASE_NIGHT_CHOICE, travel_phase(d)
        print("night OK: menu opens at tick 17 with 17 hours left")
        # B anywhere makes camp (safe default): rough sleep, WAKE, dawn.
        # Seed a quiet roll (hi >= 51) so unlit rough sleep doesn't 1/5 ambush.
        _poke_u16(d, "g_travel_rng", 59)
        d.tick(2)
        trip0 = d.trip_days()
        d.press("b", settle=12)
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        assert d.trip_days() == trip0 + 1, d.trip_days()
        d.press("a", settle=12)  # dismiss WAKE
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        march_out(d)
        print("night OK: B makes camp rough")
        # PRESS ON with a quiet seed (59 rolls hi >= 112): the march
        # resumes in the dark and ticks keep burning.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 14
        d.tick(2)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN."), ticks=600), d.rows()
        _poke_u16(d, "g_travel_rng", 59)
        d.tick(2)
        d.press("a", settle=20)  # PRESS ON
        assert d.wait_for(lambda: travel_phase(d) == PHASE_NIGHT_PRESS, ticks=300), d.rows()
        m0 = tbyte(d, "g_travel_mdist")
        d.press("b", settle=12)  # one dark micro-step
        assert tbyte(d, "g_travel_mdist") == m0 - 1, (m0, d.rows())
        assert travel_phase(d) == PHASE_NIGHT_PRESS, "stalled in the dark!"
        assert not d.text_has("[A] FIGHT"), d.rows()
        print("night OK: PRESS ON marches through (quiet seed)")
        # Pressing on through the whole clock round wraps to dawn:
        # the night costs a full day with no rest, then the morning
        # menu opens (unhealed, but alive). Seed 59 (quiet for 6+
        # straight draws) and let auto-march burn the
        # exact two ticks to 24:00; no B presses, no stolen draws.
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 22
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        trip0 = d.trip_days()
        _poke_u16(d, "g_travel_rng", 59)  # quiet x6
        assert d.wait_for(lambda: tbyte(d, "g_travel_tick") == 23, ticks=600), d.rows()
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=600), d.rows()
        assert d.trip_days() == trip0 + 1, (trip0, d.trip_days())
        assert tbyte(d, "g_travel_tick") == 0, tbyte(d, "g_travel_tick")
        assert travel_phase(d) == PHASE_MORNING, travel_phase(d)
        d.press("a", settle=12)  # dismiss WAKE
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        print("night OK: pressing on through 24:00 wraps to dawn (+1 trip day)")
        # Pressing on through 24:00 in SNOW burns 2 days; also test
        # wrap-dawn starvation faint when noprov hits threshold.
        march_out(d)
        d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_NIGHT_PRESS
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 22
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 6  # SNOW
        trip_snow = d.trip_days()
        _poke_u16(d, "g_travel_rng", 59)
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=600), d.rows()
        assert d.trip_days() == trip_snow + 2, (trip_snow, d.trip_days())
        d.press("a", settle=12)  # dismiss WAKE
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0  # CLEAR back
        print("night OK: wrap-dawn in SNOW burns +2 trip days")
        march_out(d)
        # Fresh nightfall for the ambush test: march into the dark
        # again, then PRESS ON into a seeded ambush.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 14
        d.tick(2)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN."), ticks=600), d.rows()
        _poke_u16(d, "g_travel_rng", 2)  # first draw hits
        d.press("a", settle=20)  # PRESS ON
        assert d.wait_for(lambda: travel_phase(d) == PHASE_NIGHT_PRESS, ticks=300), d.rows()
        d.pb.memory[d.r.sym.wram("g_travel_march_tick")] = 0  # park cadence
        d.press("b", settle=20)  # one dark micro-step into the ambush
        assert d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=600), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d), "night ambush lost?"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        d.press("a", settle=20)  # dismiss loot
        print("night OK: PRESS ON ambushes (seeded)")
        # Wrap-dawn starvation check: pressing through 24:00 at 0 prov
        # with g_travel_noprov=1 triggers faint right at dawn.
        d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_NIGHT_PRESS
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 22
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        _poke_provisions(d, 0)
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 1
        _poke_u16(d, "g_travel_rng", 59)
        assert d.wait_for(lambda: d.text_has("YOU FAINT")
                          or d.text_has("KOBOLDS TOOK YOU"), ticks=600), d.rows()
        print("night OK: wrap-dawn starvation triggers faint")
    finally:
        d.close()
def test_merchant():
    """Trading-post camps (camp_merchants bit): the camp menu gains the
    PROV row (SLEEP/HUNT/STUDY/PROV cursor, LEFT/RIGHT quantity, A
    bulk-buys at the route price with BOUGHT!/NEED GOLD!/FULL!
    feedback); plain camps show STAY/HUNT/STUDY only."""
    d = D()
    try:
        boot_to_journey(d)
        # March to camp 0 early (tick ~4): the route's single camp is
        # a trading post showing the full STAY/HUNT/STUDY/PROV menu.
        # Poke before select_foot consumes the natural arrival.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 4
        _poke_provisions(d, 50)
        d.poke_gold(100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0  # silence the road: deterministic camps
        d.poke_php(d.r.hero()["max_hp"])
        select_foot(d)
        s_base = d.r.sym.wram("s_route")
        price = d.pb.memory[s_base + _SROUTE["provisions_price"]]
        assert 1 <= price <= 99, price
        assert tbyte(d, "g_travel_merchant") == 1, d.rows()
        # The menu paints over several frames: retry until the rows
        # land (mid-paint samples read half-old VRAM).
        assert d.wait_for(lambda: d.text_has("CAMP - TRADER"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("PROV x1"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("HUNT"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("STUDY"), ticks=300), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)
        # Cursor cycles STAY/HUNT/STUDY/PROV/CONTINUE with wrap.
        for want, row in ((1, "> HUNT"), (2, "> STUDY"), (3, "> PROV"),
                          (4, "> CONTINUE"), (0, "> SLEEP")):
            d.press("down", settle=12)
            assert d.wait_for(lambda: travel_choice(d) == want, ticks=120), (want, d.rows())
            assert d.text_has(row), d.rows()
        menu_goto(d, 3)
        print("merchant OK: trader camp shows STAY/HUNT/STUDY/PROV/CONTINUE with wrap")
        # Quantity: RIGHT x2 -> x3 with the summed price on the row.
        d.press("right", settle=12)
        assert d.wait_for(lambda: d.text_has("PROV x2"), ticks=120), d.rows()
        d.press("right", settle=12)
        assert d.wait_for(lambda: d.text_has("PROV x3"), ticks=120), d.rows()
        assert d.text_has("PROV x3 %dG" % (3 * price)), d.rows()
        print("merchant OK: quantity adjusts with summed price")
        # Buy x3: provisions +3, gold -3*price, BOUGHT!.
        f0 = d.prov()
        g0 = d.gold()
        d.press("a", settle=30)
        d.tick(20)  # blind settle: polling rows() disturbs the paint window
        assert d.text_has("BOUGHT!"), d.rows()
        assert d.prov() == f0 + 3, (f0, d.prov())
        assert d.gold() == g0 - 3 * price, (g0, d.gold())
        print("merchant OK: bulk buy +3 prov for %dG" % (3 * price))
        # Poor: a short purse bloops NEED GOLD! and charges nothing.
        d.poke_gold(price - 1)
        d.press("left", settle=12)  # qty 3 -> 2 (still unaffordable)
        d.press("left", settle=12)  # qty 2 -> 1
        assert d.wait_for(lambda: d.text_has("PROV x1"), ticks=120), d.rows()
        f0 = d.prov()
        d.press("a", settle=30)
        d.tick(20)
        assert d.text_has("NEED GOLD!"), d.rows()
        assert d.prov() == f0, d.prov()
        assert d.gold() == price - 1, d.gold()
        print("merchant OK: short purse refuses, charges nothing")
        # Full: a full pack bloops FULL! and charges nothing.
        d.poke_gold(100)
        _poke_provisions(d, 99)
        d.press("a", settle=30)
        d.tick(20)
        assert d.text_has("FULL!"), d.rows()
        assert d.gold() == 100, d.gold()
        print("merchant OK: full pack refuses, charges nothing")
        # SLEEP at the trader camp: heals, burns, dawns to morning.
        _poke_provisions(d, 50)
        d.poke_php(5)
        menu_goto(d, 0)  # SLEEP row
        d.press("a", settle=30)  # SLEEP
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        d.press("a", settle=12)  # dismiss into the morning menu
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        march_out(d)
        print("merchant OK: trader-camp sleep heals and dawns")
        # The next camp is plain (only camp 0 trades): STAY row, plus
        # HUNT/STUDY rows while the clock fits them.  Arrive early.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 4
        assert _march_to_camp(d), d.rows()
        assert tbyte(d, "g_travel_merchant") == 0, d.rows()
        assert d.wait_for(lambda: d.text_has("CAMP"), ticks=300), d.rows()
        assert d.text_has("> SLEEP"), d.rows()
        assert d.text_has("HUNT"), d.rows()
        assert d.text_has("STUDY"), d.rows()
        assert not d.text_has("PROV"), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)
        assert camp_sleep(d) == "dawned", d.rows()
        print("merchant OK: plain camp shows STAY/HUNT/STUDY, no PROV")
    finally:
        d.close()


def test_camp_decisions():
    """Camp decision menu: STAY/HUNT/STUDY rows by day (PROV on traders);
    HUNT forages (+6 ticks, no marker progress) and STUDY banks a
    next-dawn shortcut (+4 ticks) while the clock fits them before
    nightfall; late arrivals offer STAY only; the bank applies at the
    next dawn and the trip marches on."""
    d = D()
    try:
        boot_to_journey(d)
        # Arrive camp 0 (trader) early: full STAY/HUNT/STUDY/PROV menu.
        # Poke before select_foot consumes the natural arrival.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 4
        _poke_provisions(d, 50)
        d.poke_gold(100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0  # silence the road
        d.poke_php(d.r.hero()["max_hp"])
        select_foot(d)
        t0 = tbyte(d, "g_travel_tick")
        assert tbyte(d, "g_travel_merchant") == 1, d.rows()
        assert d.text_has("> SLEEP"), d.rows()
        assert d.text_has("HUNT"), d.rows()
        assert d.text_has("STUDY"), d.rows()
        assert d.text_has("PROV x1"), d.rows()
        print("camp-decisions OK: early camp shows STAY/HUNT/STUDY/PROV")
        # HUNT: +6 ticks, forage, marker untouched, menu persists.
        menu_goto(d, 1)
        f0 = d.prov()
        m0 = tbyte(d, "g_travel_mdist")
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("YOU HUNT DEER."), ticks=300), d.rows()
        got = tbyte(d, "g_travel_amount")
        assert d.prov() == f0 + got - 2, (f0, d.prov(), got)
        assert tbyte(d, "g_travel_tick") == t0 + 6, (t0, d.rows())
        assert tbyte(d, "g_travel_mdist") == m0, d.rows()
        d.press("a", settle=12)  # dismiss; cursor funnels back to STAY
        assert d.wait_for(lambda: d.text_has("> SLEEP"), ticks=300), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)
        print("camp-decisions OK: HUNT +6 ticks, +%d prov, no progress" % got)
        # STUDY: +4 ticks, banks the shortcut, marker untouched.
        menu_goto(d, 2)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("YOU STUDY MAP."), ticks=300), d.rows()
        saved = tbyte(d, "g_travel_amount")
        assert tbyte(d, "g_travel_study_bank") == saved, (saved, d.rows())
        assert tbyte(d, "g_travel_tick") == t0 + 10, (t0, d.rows())
        assert tbyte(d, "g_travel_mdist") == m0, d.rows()
        d.press("a", settle=12)  # dismiss; outings priced out -> STAY
        assert d.wait_for(lambda: travel_choice(d) == 0, ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("> SLEEP"), ticks=300), d.rows()
        assert not d.text_has("HUNT"), d.rows()
        assert not d.text_has("STUDY"), d.rows()
        assert d.text_has("PROV x1"), d.rows()
        print("camp-decisions OK: STUDY +4 ticks, bank %d, late rows hide" % saved)
        # PROV still buys on the trader row (up-wrap skips hidden rows).
        menu_goto(d, 3)
        assert d.text_has("> PROV"), d.rows()
        f0 = d.prov()
        g0 = d.gold()
        price = d.pb.memory[d.r.sym.wram("s_route") + _SROUTE["provisions_price"]]
        d.press("a", settle=30)
        d.tick(20)
        assert d.text_has("BOUGHT!"), d.rows()
        assert d.prov() == f0 + 1, (f0, d.prov())
        assert d.gold() == g0 - price, (g0, d.gold())
        print("camp-decisions OK: PROV buys after outings")
        # STAY: WAKE into the morning menu; the dawn consumed the bank.
        menu_goto(d, 0)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        d.press("a", settle=12)
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        assert tbyte(d, "g_travel_study_bank") == 0, d.rows()
        mdist = tbyte(d, "g_travel_mdist")
        assert 8 <= mdist <= 18, mdist
        march_out(d)
        print("camp-decisions OK: STAY dawns, bank consumed, fresh leg %d" % mdist)
        # Late arrival: outings hidden, STAY only (plain camp).
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 14
        t1 = tbyte(d, "g_travel_tick")
        assert _march_to_camp(d), d.rows()
        assert tbyte(d, "g_travel_tick") == t1 + 14, (t1, d.rows())
        assert tbyte(d, "g_travel_merchant") == 0, d.rows()
        assert d.text_has("> SLEEP"), d.rows()
        assert not d.text_has("HUNT"), d.rows()
        assert not d.text_has("STUDY"), d.rows()
        assert not d.text_has("PROV"), d.rows()
        assert camp_sleep(d) == "dawned", d.rows()
        print("camp-decisions OK: dusk camp offers STAY only")
    finally:
        d.close()


def test_camp_continue():
    """CONTINUE marches on from a camp without sleeping: fresh marker
    roll, no WAKE, no trip-day tally, clock keeps running.  Reaching
    the next marker works the same as after a march-out."""
    d = D()
    try:
        boot_to_journey(d)
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 4
        select_foot(d)
        assert d.wait_for(lambda: d.text_has("> SLEEP"), ticks=300), d.rows()
        assert d.text_has("CONTINUE"), d.rows()
        t0 = tbyte(d, "g_travel_tick")
        trip0 = d.trip_days()
        menu_goto(d, 4)  # up-wrap lands on CONTINUE directly
        assert d.text_has("> CONTINUE"), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: travel_phase(d) == PHASE_MARCHING, ticks=120), d.rows()
        assert not d.text_has("YOU WAKE UP"), d.rows()
        assert d.trip_days() == trip0, d.trip_days()
        assert tbyte(d, "g_travel_tick") >= t0, (t0, d.rows())
        mdist = tbyte(d, "g_travel_mdist")
        assert 8 <= mdist <= 18, mdist
        print("camp-continue OK: marched on with fresh leg %d, no sleep" % mdist)
        # The continued leg reaches the next camp like any march;
        # STUDY at camp followed by CONTINUE consumes g_travel_study_bank
        # on the new leg as well.
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 5
        assert _march_to_camp(d), d.rows()
        assert travel_phase(d) == PHASE_CAMP, (travel_phase(d), d.rows())
        assert d.wait_for(lambda: d.text_has("> SLEEP"), ticks=300), d.rows()
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_study_bank")] = 4
        _poke_u16(d, "g_travel_rng", 1234)  # pinned leg roll (seed 1234 rolls < 10 before -4)
        menu_goto(d, 4)  # CONTINUE
        d.press("a", settle=20)
        assert d.wait_for(lambda: travel_phase(d) == PHASE_MARCHING, ticks=120), d.rows()
        assert tbyte(d, "g_travel_study_bank") == 0, tbyte(d, "g_travel_study_bank")
        mdist_banked = tbyte(d, "g_travel_mdist")
        assert mdist_banked <= 14, mdist_banked  # min(18) - bank(4) <= 14
        print("camp-continue OK: CONTINUE consumed study_bank (leg %d)" % mdist_banked)
        print("camp-continue OK: continued leg reaches the next camp")
    finally:
        d.close()


def test_camp():
    """Marker camp (shipped tuning): the camp holds the march (never
    auto-advances, clock frozen); arrival shows the CAMPED text and
    the STAY row (cursor 0); sleeping heals full, tallies
    exactly 1 trip day at today's rate, dawns with a fresh marker
    (trip count +1, clock reset, global untouched)."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        # Arrive camp 0 early (natural roll 10-18 could nightfall):
        # HUNT/STUDY rows show, clock still day.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 6
        select_foot(d)
        assert d.wait_for(lambda: d.text_has("CAMP"), ticks=200), d.rows()
        assert d.wait_for(lambda: d.text_has("> SLEEP"), ticks=200), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)
        # Camp holds: no auto-march, clock and counters frozen.
        tick0 = tbyte(d, "g_travel_tick")
        left0 = tbyte(d, "g_travel_left")
        d.tick(90)
        assert not is_marching(d), "started marching on its own!"
        assert tbyte(d, "g_travel_tick") == tick0, "clock ran at camp!"
        assert tbyte(d, "g_travel_left") == left0, "auto-advanced at camp!"
        print("camp-hold OK: stayed stopped for 90 frames")
        # SLEEP: full heal, exactly 1 day at today's rate, dawn anew.
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 50)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.poke_php(5)
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        trip0 = d.trip_days()
        rate0 = tbyte(d, "g_travel_wrate")
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.r.hero()["hp"] == d.r.hero()["max_hp"], d.r.hero()
        assert d.trip_days() == trip0 + 1, d.trip_days()
        assert d.day() == 180, d.day()
        assert d.prov() == 50 - rate0, (d.prov(), rate0)
        # Dawn reset the clock (the march-out may already have ticked
        # once on its 16-frame cadence, so bound it instead of == 0).
        assert tbyte(d, "g_travel_tick") <= 1, tbyte(d, "g_travel_tick")
        assert tbyte(d, "g_travel_day") == 2, tbyte(d, "g_travel_day")
        mdist = tbyte(d, "g_travel_mdist")
        assert 10 <= mdist <= 18, mdist
        assert is_marching(d), "did not resume marching"
        print("camp-sleep OK: full heal, +1 trip day, fresh marker %d" % mdist)
        # Chain: extend the trip and march to the next camp, verifying
        # immediate OAM dot snap right when YOU REACHED A SAFE CAMP.
        # appears (before dismissing the popup).
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 6
        oam_x = d.r.sym.wram("shadow_OAM") + PLAYER_OAM_X
        assert d.wait_for(lambda: tbyte(d, "g_travel_msg") == MSG_CAMPED, ticks=600), d.rows()
        dot1 = d.pb.memory[d.r.sym.wram("g_travel_mpos") + 1]
        assert d.pb.memory[oam_x] == 24 + (dot1 - 2) * 8, (d.pb.memory[oam_x], dot1)
        d.press("a", settle=12)  # dismiss CAMPED
        assert d.pb.memory[oam_x] == 24 + (dot1 - 2) * 8, (d.pb.memory[oam_x], dot1)
        print("camp OK: hero landed on the next camp dot")
        trip1 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() == trip1 + 1, d.trip_days()
        print("camp OK: marker chain marches and sleeps")
    finally:
        d.close()


def test_tick():
    """Clock cadence: the auto-march burns exactly 1 tick per 16
    frames; B advances exactly 1 tick instantly (identical cost);
    ticks and marker distance move together while days and
    provisions never move."""
    d = D()
    try:
        boot_to_journey(d)
        # Journey opens on the day-1 morning menu: silence the road,
        # disarm ruins, and stock up before marching out.
        _poke_provisions(d, 100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.tick(2)
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 60
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 0
        d.tick(2)
        march_out(d)
        # Sync to a step boundary, then measure four consecutive
        # cadences. PyBoy host frames don't map 1:1 to game frames,
        # so steadiness (a tight band around the calibrated cadence)
        # is asserted, not an exact number.  The 16-frame game tick
        # vs host ticks beats deterministically (phase quantization
        # shifts with the paint/fast-path cycle mix, mean unchanged):
        # allow a 2-wide spread with the mean pinned.
        t0 = tbyte(d, "g_travel_tick")
        assert d.wait_for(lambda: tbyte(d, "g_travel_tick") != t0,
                          ticks=120), d.rows()
        counts = []
        for _ in range(4):
            t1 = tbyte(d, "g_travel_tick")
            n = 0
            for _ in range(120):
                d.tick(1)
                n += 1
                if tbyte(d, "g_travel_tick") != t1:
                    break
            counts.append(n)
        assert max(counts) - min(counts) <= 2, counts
        assert all(12 <= n <= 22 for n in counts), counts
        assert 17 <= sum(counts) / 4 <= 19, counts
        print("tick OK: auto cadence steady at %d host frames/micro-step" % counts[0])
        # B: one instant micro-step, identical cost.
        t2 = tbyte(d, "g_travel_tick")
        m2 = tbyte(d, "g_travel_mdist")
        day0 = d.day()
        prov0 = d.prov()
        d.press("b", settle=12)
        assert tbyte(d, "g_travel_tick") == t2 + 1, (t2, d.rows())
        assert tbyte(d, "g_travel_mdist") == m2 - 1, (m2, d.rows())
        assert d.day() == day0 and d.prov() == prov0, (day0, d.day())
        print("tick OK: B advances exactly 1 tick, no day/prov burn")
        # 1px-per-frame OAM stride & walk-tile toggle between ticks,
        # plus smooth vertical time-of-day gauge (sun/track/moon on col 19,
        # sliding arrow on shadow_OAM[37], no old digital ":00" clock text).
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 0
        d.tick(2)
        oam_x = d.r.sym.wram("shadow_OAM") + PLAYER_OAM_X
        oam_t = oam_x + 1
        clk_oam = d.r.sym.wram("shadow_OAM") + 37 * 4
        xs = []
        tiles = []
        clk_ys = []
        for _ in range(40):
            xs.append(d.pb.memory[oam_x])
            tiles.append(d.pb.memory[oam_t])
            clk_ys.append(d.pb.memory[clk_oam])
            d.tick(1)
        assert max(xs) > min(xs), xs
        assert {98, 99}.issubset(set(tiles)), tiles
        # Arrow slides smoothly down (monotonically increasing Y in 88..128).
        assert clk_ys[0] >= 88 and max(clk_ys) > min(clk_ys), clk_ys
        assert all(clk_ys[i] <= clk_ys[i + 1] for i in range(len(clk_ys) - 1)), clk_ys
        assert d.pb.memory[clk_oam + 1] == 156, d.pb.memory[clk_oam + 1]
        assert d.pb.memory[clk_oam + 2] == 196, d.pb.memory[clk_oam + 2]
        # Vertical gauge tiles on col 19: sun (246), track (161), moon (194).
        assert d.pb.memory[0x9800 + 8 * 32 + 19] == 246, d.pb.memory[0x9800 + 8 * 32 + 19]
        for r in range(9, 15):
            assert d.pb.memory[0x9800 + r * 32 + 19] == 161, (r, d.pb.memory[0x9800 + r * 32 + 19])
        assert d.pb.memory[0x9800 + 15 * 32 + 19] == 194, d.pb.memory[0x9800 + 15 * 32 + 19]
        # No old digital clock text on screen.
        assert not d.text_has(":00"), d.rows()
        d.pb.memory[d.r.sym.wram("g_travel_phase")] = PHASE_NIGHT_CHOICE
        d.pb.memory[d.r.sym.wram("g_travel_trip_days")] = 12
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 16
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 18
        d.press("down", settle=10)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN."), ticks=120), d.rows()
        assert not d.text_has(":00"), d.rows()
        assert d.pb.memory[clk_oam] == 128, d.pb.memory[clk_oam]
        print("tick OK: smooth OAM stride, walk toggle, and smooth time-of-day gauge")
    finally:
        d.close()


def test_rough():
    """Nightfall mid-leg opens the night choice (no more forced
    sleeps): MAKE CAMP sleeps rough (half heal rounded down, trip
    day tallies, remaining marker ticks carry over). Unlit camps
    roll the 1/5 night ambush (seeded travel stream, one draw per
    sleep). PRESS ON keeps marching (covered in test_night)."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        # Disarm everything up front: a prompt staged during a later
        # dismiss-settle would hold the march and poison the poke
        # timing below. Silence the pool, disarm ruins, stock up.
        _poke_provisions(d, 100)
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0
        d.tick(2)
        max_hp = d.r.hero()["max_hp"]
        # Quiet rough sleep (seed 32 rolls 41 > 35): night menu at
        # the day boundary, MAKE CAMP heals half, tallies the day,
        # and dawns with the remaining marker ticks kept.
        assert camp_sleep(d) == "dawned", d.rows()
        d.poke_php(5)
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 15
        trip0 = d.trip_days()
        _poke_u16(d, "g_travel_rng", 32)
        d.tick(2)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN.")
                          and d.text_has("8 MORE HOURS."), ticks=300), d.rows()
        assert travel_choice(d) == 0, travel_choice(d)  # PRESS ON default
        menu_goto(d, 1)  # MAKE CAMP
        d.press("a", settle=30)  # CAMP on the spot
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        assert d.r.hero()["hp"] == 5 + (max_hp - 5) // 2, d.r.hero()
        assert d.trip_days() == trip0 + 1, d.trip_days()
        assert tbyte(d, "g_travel_mdist") == 8, tbyte(d, "g_travel_mdist")
        assert tbyte(d, "g_travel_tick") == 0, tbyte(d, "g_travel_tick")
        d.press("a", settle=12)  # dismiss WAKE
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        march_out(d)
        print("rough OK: half heal, +1 trip day, 8 marker ticks kept")
        # Ambush rough sleep (seed 1 rolls 2 <= 35): FIGHT stages,
        # winning finishes the rough sleep -> WAKE -> MORNING menu.
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 15
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _poke_u16(d, "g_travel_rng", 1)
        d.tick(2)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN."), ticks=300), d.rows()
        trip_amb0 = d.trip_days()
        menu_goto(d, 1)  # MAKE CAMP
        d.press("a", settle=30)  # CAMP into the ambush
        assert d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=300), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d), "rough ambush lost?"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        d.press("a", settle=20)  # dismiss loot -> dawns directly into MORNING
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        assert d.trip_days() == trip_amb0 + 1, (trip_amb0, d.trip_days())
        assert tbyte(d, "g_travel_tick") == 0, tbyte(d, "g_travel_tick")
        march_out(d)
        print("rough OK: post-ambush victory dawns cleanly without night loop")
        # Empty battle pool fallback (surprise_count == 0) with ambush
        # seed 1 completes a quiet rough sleep instead of softlocking.
        d.pb.memory[d.r.sym.wram("s_route") + _foot_base(d) + _SMETHOD["surprise_count"]] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_tick")] = 15
        _poke_u16(d, "g_travel_rng", 1)
        assert d.wait_for(lambda: d.text_has("THE SUN IS DOWN."), ticks=300), d.rows()
        menu_goto(d, 1)  # MAKE CAMP
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."), ticks=300), d.rows()
        d.press("a", settle=12)
        assert d.wait_for(lambda: menu_open(d), ticks=300), d.rows()
        print("rough OK: empty battle pool completes quiet rough sleep")
    finally:
        d.close()


def test_acts():
    """Per-road, per-act journey tables (shipped tuning): chapter 1
    walks the act-1 road (2 steps, 1 camp), the town signpost walks the
    2-step road to the desolate field, whose signpost loops back
    to the field (4 steps), and chapter 2 walks the act-2 road
    (10 steps)."""
    d = None
    try:
        # Act-1 road on chapter 1: 2 steps to town.
        d = D()
        assert d.r.variable(1) == 1, d.r.variable(1)
        boot_to_journey(d)
        select_foot(d)
        assert d.total_steps() == 2, d.total_steps()
        print("act-1 road OK: 2 steps")
        _finish_trip(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        # Outward leg from the town signpost: 2 steps to the
        # desolate field (the loop's middle leg).  Restock first: the
        # act-1 leg eats the starting rations and the signpost refuses
        # walkers below 4 prov (deterministic gate, not weather luck).
        _poke_provisions(d, 30)
        assert d.prov() == 30, d.prov()
        for _ in range(5):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        open_board_go(d)
        wait_idle(d)
        assert d.total_steps() == 2, d.total_steps()
        print("outward road OK: 2 steps")
        # Provision for the loop (the demo boots light and the
        # outward leg eats the rations; like the other poke setups):
        # 2 + 4 steps at 3/day, plus detour margin.
        import struct
        d.poke_php(15)
        addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 100)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        d.tick(2)
        assert d.prov() == 100, d.prov()
        st = _walk_until_scene(d, SCENE_ACT2_SWAMP, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("desolate trip OK: arrived at the desolate field")
        # Loop closer from the desolate signpost: 4 steps to the field.
        for _ in range(4):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("up", settle=14)
        open_board_go(d)
        wait_idle(d)
        assert d.total_steps() == 4, d.total_steps()
        print("loop road OK: 4 steps")
        st = _walk_until_scene(d, SCENE_ACT2_FIELD, "desolate->field")
        assert (st["player_x"], st["player_y"]) == (5, 7), st
        print("return trip OK: loop closed back on the field")
        d.close()
        d = None
        # Same road, different act: chapter 2 walks the act-2 table.
        # (Poke after boot: NEW GAME resets the chapter to 1.)
        d = D()
        boot_to_overworld(d)
        import struct
        addr = d.r.state + OFF_VARIABLES + 2 * (1 - 1)
        raw = struct.pack("<h", 2)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        d.tick(2)
        assert d.r.variable(1) == 2, d.r.variable(1)
        st = d.scene()
        d.press("down")
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        open_board_go(d)
        select_foot(d)
        assert d.total_steps() == 10, d.total_steps()
        print("act-2 road OK: 10 steps")
    finally:
        if d is not None:
            d.close()


def test_full():
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        assert tbyte(d, "g_travel_mcount") >= 2, tbyte(d, "g_travel_mcount")
        stops = 0
        seen = 0
        prev_event = 255
        last_trip = 0
        for _ in range(160):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_PORT_TOWN:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
            elif d.screen() == SCREEN_JOURNEY:
                last_trip = d.trip_days()
                cur = d.pb.memory[d.r.sym.wram("g_travel_event")]
                if cur != 255 and prev_event == 255:
                    seen += 1
                prev_event = cur
                if d.text_has("TRAVELER NEEDS"):
                    d.press("a", settle=20)  # help
                    d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300)
                    d.press("a", settle=20)
                elif d.text_has("AMBUSH!"):
                    d.press("a", settle=20)
                elif d.text_has("explore them?"):
                    d.press("down", settle=12)  # toggle to IGNORE
                    assert d.wait_for(lambda: d.text_has("EXPLORE>IGNORE"),
                                      ticks=200), d.rows()
                    d.press("a", settle=20)
                    assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                      ticks=300), d.rows()
                    d.press("a", settle=20)
                else:
                    if _idle_cursor(d) is not None:
                        stops += 1
                        assert camp_sleep(d) == "dawned", d.rows()
                        continue
                    elif is_marching(d) and cur == 255 and tbyte(d, "g_travel_msg") == 0:
                        d.tick(20)  # auto-marching between checkpoints
                    elif d.text_has(">") or d.text_has("[A]"):
                        d.press("a", settle=20)
                    elif _painted_message(d):
                        d.press("a", settle=20)
                    else:
                        d.tick(15)
            else:
                d.tick(30)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
        assert stops >= 1, "expected >=1 marker camps, got %d" % stops
        # Arrival settles the trip tally against the global countdown
        # (frozen mid-trip) and zeroes the tally for the next trip.
        assert d.trip_days() == 0, d.trip_days()
        assert d.day() == 180 - last_trip, (180, last_trip, d.day())
        print("full-trip arrival OK; gold %d; camps %d; rare events %d; settled %d days"
              % (d.gold(), stops, seen, last_trip))
    finally:
        d.close()


def test_weather():
    """Ambient weather (shipped act-2 tuning): marching rolls a weather
    condition on the travel stream and the day's burn follows it."""
    WX = ["CLEAR", "RAIN", "STORM", "HEAT", "COLD", "WIND", "SNOW", "FOG"]
    d = D()
    try:
        boot_to_journey(d)
        # Hero starts marching from col 2 and stops at checkpoint #1, having
        # rolled weather and burned day/prov along the way.
        select_foot(d)
        w = d.weather()
        assert 0 <= w <= 7, w
        trip0 = d.trip_days()
        f0 = d.prov()
        # Leave the camp (press B) for one clean sleep and check delta.
        # The burn lands with the sleep (trip/prov/weather move together);
        # wait for the trip tally to move, not the step counter.
        d.press("b", settle=12)
        assert d.wait_for(lambda: d.trip_days() != trip0, ticks=300), d.rows()
        w = d.weather()
        assert 0 <= w <= 7, w
        dd = d.trip_days() - trip0
        assert dd in (1, 2), (trip0, d.trip_days(), WX[w])
        if WX[w] == "SNOW":
            assert dd == 2, (trip0, d.trip_days())
        df = f0 - d.prov()
        assert 1 <= df <= 5, (f0, d.prov(), WX[w])
        print("weather OK: %s, trip +%d, prov -%d"
              % (WX[w], dd, df))
    finally:
        d.close()


def test_fixes():
    """Verify travel-demo bug fixes on the shipped ROM:
    1. Exact-ration consumption does not count as a starving day.
    2. Same-screen cursor moves keep LCD on (no white flash).
    3. Snow burns 2 days; a NONE start rolls the deterministic SNOW
       open pick; the single-shift latch blocks a second change."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        # Arrive camp 0 early (natural roll 10-18 could nightfall).
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 6
        select_foot(d)
        # Silence the road (pool + ruins) so only sleeps burn days.
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        # 1. Exact rations: 4 prov with 4/day SLEEP (no weather delta,
        # CLEAR poke below) -> noprov == 0. STAY is the default row.
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 4)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        # Force CLEAR weather, latched (shifts=maxed) with stay=5 so the
        # stay roll cannot leave: rate == 3.  Direct poke, no tick: any
        # marched frame would burn a day and poison the exact-rations
        # assert below.
        addr_gear = d.r.state + OFF_VARIABLES + 2 * (14 - 1)
        raw = struct.pack("<h", 4)
        d.pb.memory[addr_gear] = raw[0]
        d.pb.memory[addr_gear + 1] = raw[1]
        s_route = d.r.sym.wram("s_route")
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.pb.memory[s_route + _SROUTE_STAY] = 5  # CLEAR stay: always holds
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 0
        _poke_u16(d, "g_travel_rng", 1)
        d.tick(2)
        assert d.pb.memory[d.r.sym.wram("g_is_cgb")] == 1, "expected CGB boot"
        d.pb.memory[0xFF4F] = 1
        d.pb.memory[0x9BFF] = 0x5A
        d.pb.memory[0xFF4F] = 0
        d.press("down", settle=12)  # cursor nudge (blip, no LCD-off)
        d.pb.memory[0xFF4F] = 1
        sentinel = d.pb.memory[0x9BFF]
        d.pb.memory[0xFF4F] = 0
        assert sentinel == 0x5A, \
            "VBK=1 sentinel wiped (0x%02X): ui_lcd_off() ran on cursor move!" % sentinel
        menu_goto(d, 0)  # back to STAY (the decision menu cycles now)
        d.press("a", settle=30)  # SLEEP
        assert d.wait_for(lambda: d.text_has("YOU WAKE UP."),
                          ticks=300), d.rows()
        assert d.prov() == 0, d.prov()
        assert d.pb.memory[d.r.sym.wram("g_travel_noprov")] == 0, \
            "exact rations counted as starving day!"
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_gear] = raw[0]
        d.pb.memory[addr_gear + 1] = raw[1]
        d.press("a", settle=20)
        # Leave the dawn menu marching (camp_sleep needs a real camp,
        # not the morning menu), then march to the next camp. Silence
        # the road first so only sleeps burn days: the pool could
        # otherwise stage a victory (extra day burn), ruins would
        # preempt the march.
        _fq0, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq0] = 0
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        raw = struct.pack("<h", 100)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        march_out(d)
        # Extend the short road: the next reach must camp (left 1
        # would arrive instead).
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 5
        assert _march_to_camp(d), d.rows()
        # 2. Snow double-burn + open pick + single-shift latch: force
        # route weather weights in WRAM (stay 0 everywhere so any held
        # weather always leaves deterministically, no RNG involved).
        # The tally always precedes the dawn roll: sleep at NONE tallies
        # 1 and dawns the SNOW open pick; sleeping at SNOW tallies 2.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 0  # stay: always leave
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.tick(2)
        # Leave the dawn menu and march to the next camp: camp_sleep
        # needs a real camp (morning flag clear). The road is already
        # silent from the pool/ruins pokes above.
        trip0 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.weather() == 6, d.rows()  # SNOW open pick
        assert d.trip_days() == trip0 + 1, ("NONE sleep tallies 1", trip0, d.trip_days())
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_held")] == 0
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 0
        # March on (short leg, snow day: no night) and sleep at SNOW.
        # Short road (2 camps): extend the trip so the snow marches
        # below reach camps instead of arriving.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 5
        assert _march_to_camp(d), d.rows()
        trip1 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() == trip1 + 2, ("SNOW sleep tallies 2", trip1, d.trip_days())
        # Switch weights to CLEAR=100, SNOW=0; reset the latch by hand
        # (it was spent by the snow dawn). The sleep tallies at SNOW
        # (2 days) and dawns the single allowed change to CLEAR.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 0 else 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 5
        assert _march_to_camp(d), d.rows()
        trip2 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.wait_for(lambda: d.weather() == 0, ticks=300), d.rows()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert d.trip_days() == trip2 + 2, ("SNOW tally, then change", trip2, d.trip_days())
        # 3. The latch holds: with shifts used up, SNOW weights cannot
        # pull the trip back (no sunny-rainy-sunny).
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 5
        assert _march_to_camp(d), d.rows()
        trip3 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.weather() == 0, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert d.trip_days() == trip3 + 1, ("CLEAR tally under the latch", trip3, d.trip_days())
        print("fixes OK: exact rations, LCD-on cursor, SNOW (+2), change (+2), latch holds")
    finally:
        d.close()


# s_route WRAM offsets (src/game/travel_layout.json, emitted by the
# journey compiler next to travel_content.c — never hardcoded here;
# the generated _Static_assert pins drift loudly at link time).
def _travel_layout():
    import json as _json
    with open("src/game/travel_layout.json", encoding="utf-8") as _f:
        return _json.load(_f)


_TRAVEL_LAYOUT = _travel_layout()
_SROUTE = _TRAVEL_LAYOUT["fields"]["TravelRoute"]
_SMETHOD = _TRAVEL_LAYOUT["fields"]["TravelMethod"]
_SROUTE_W = _SROUTE["weather_weight"]
_SROUTE_STAY = _SROUTE["weather_stay"]
_SROUTE_DECAY = _SROUTE["weather_decay"]


def _foot_base(d):
    """WRAM base of the running journey's foot method (per-route method
    order comes from the layout, so a reordered methods list cannot
    silently desync the test)."""
    rid = _TRAVEL_LAYOUT["route_order"][tbyte(d, "g_travel_route")]
    midx = _TRAVEL_LAYOUT["methods"][rid]["foot"]
    return _SROUTE["methods"] + midx * _TRAVEL_LAYOUT["sizes"]["TravelMethod"]


def _foot_offsets(d):
    """(frequency, pool_count, pool_event, pool_weight) WRAM addresses
    for the running journey's foot method."""
    base = d.r.sym.wram("s_route") + _foot_base(d)
    return (base + _SMETHOD["frequency"], base + _SMETHOD["pool_count"],
            base + _SMETHOD["pool_event"], base + _SMETHOD["pool_weight"])


def _event_index(name):
    """Index of a journey event in g_travel_events (from travel_layout.json)."""
    ids = _TRAVEL_LAYOUT["event_order"]
    assert name in ids, (name, ids)
    return ids.index(name)


def test_wxshift():
    """Stay/decay fifths + the single-shift latch (deterministic WRAM
    staging, no RNG dependence except the distribution check):
    1. stay=5 holds forever (sunny persistence, any held count);
    2. decayed-to-zero always leaves for the sole weighted weather;
    3. the latch blocks a second change (no sunny-rainy-sunny);
    4. over 300 seeded days at chance 3/5, the stay fraction is ~3/5."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        s_route = d.r.sym.wram("s_route")
        # No pool events during the shift tests (frequency 0).
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.tick(2)
        # 1. stay=5: CLEAR holds at held=7 with shifts unused.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 0 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 5
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 7
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.tick(2)
        _stage_checkpoint(d)
        trip0 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() != trip0, d.trip_days()
        assert d.weather() == 0, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 0
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_held")] == 8
        # 2. decayed to zero: CLEAR (stay 1, decay 1, held 1 -> chance 0)
        # always leaves; sole-weighted RAIN is picked, shifts becomes 1.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 1 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 1
            d.pb.memory[s_route + _SROUTE_DECAY + i] = 1
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.tick(2)
        _stage_checkpoint(d)
        trip0 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() != trip0, d.trip_days()
        assert d.weather() == 1, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_held")] == 0
        # 3. latch: weights now point at STORM, but the used-up shift
        # budget keeps the trip on RAIN.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 2 else 0
        d.tick(2)
        _stage_checkpoint(d)
        trip0 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() != trip0, d.trip_days()
        assert d.weather() == 1, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        print("wxshift latch OK: stay=5 holds, zero-chance leaves once, second change blocked")
        # 3c. The latched condition persists: a 12-step march under
        # SNOW-only weights keeps the trip on RAIN with the shift
        # budget spent (a trip holds at most two conditions).
        _stage_checkpoint(d)
        raw = struct.pack("<h", 30000)
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        for _ in range(20):
            if _idle_cursor(d) is not None:
                assert camp_sleep(d) == "dawned", d.rows()
            else:
                d.tick(16)  # full auto-march cadence per round
            assert d.weather() == 1, d.weather()
            assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert tbyte(d, "g_travel_left") < 20, tbyte(d, "g_travel_left")
        print("wxshift latch OK: second weather persists on the march")
        # 3b. Snow burns 2 days: the first sleep burns the poked NONE
        # day (1 day) and dawns the deterministic SNOW open pick; the
        # next sleep burns the snow day double.
        _stage_checkpoint(d)
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.tick(2)
        trip0 = d.trip_days()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.weather() == 6, d.weather()  # SNOW open pick
        assert d.trip_days() == trip0 + 1, (trip0, d.trip_days())
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0  # silence the road: no victory burns
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mdist")] = 5
        assert _march_to_camp(d), d.rows()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.trip_days() == trip0 + 1 + 2, (trip0, d.trip_days())
        print("wxshift snow OK: SNOW day tallies 2 days")
        # 4. distribution: RAIN stay 4 decay 1 at held 1 (chance 3/5)
        # over 300 decorrelated seeds lands near 3/5.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 50 if i in (0, 1) else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 4
            d.pb.memory[s_route + _SROUTE_DECAY + i] = 1
        raw = struct.pack("<h", 100)
        addr_day = d.r.state + OFF_VARIABLES + 2 * (10 - 1)
        d.pb.memory[addr_day] = raw[0]
        d.pb.memory[addr_day + 1] = raw[1]
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 30000)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        stays = 0
        rounds = 300
        rng_addr = d.r.sym.wram("g_travel_rng")
        for seed in range(1, rounds + 1):
            _stage_checkpoint(d)
            d.pb.memory[d.r.sym.wram("g_travel_weather")] = 1  # RAIN
            d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 1
            d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
            raw = struct.pack("<H", (seed * 997 + 1) & 0xFFFF)
            d.pb.memory[rng_addr] = raw[0]
            d.pb.memory[rng_addr + 1] = raw[1]
            d.pb.memory[addr_day] = 100  # global stays put mid-trip
            d.pb.memory[addr_day + 1] = 0
            d.pb.memory[d.r.sym.wram("g_travel_trip_days")] = 50  # pin the tally (300 sleeps would saturate it)
            d.tick(2)
            trip0 = d.trip_days()
            for _ in range(4):  # B can drop (edge-triggered); retry it
                d.press("b", settle=30)  # SLEEP: one tally, one dawn roll
                if d.wait_for(lambda: d.trip_days() != trip0, ticks=120):
                    break
            # Wait for the tally, then let the writes land (they trail
            # the trip counter by a frame) before reading the latch.
            assert d.trip_days() == trip0 + 1, (seed, trip0, d.trip_days())
            d.tick(3)
            d.press("a", settle=12)  # dismiss WAKE
            # stayed <=> no shift consumed (both weathers were weighted,
            # so any leave always finds a target and trips the latch).
            if d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 0:
                stays += 1
            else:
                assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        frac = stays / rounds
        assert 0.45 <= frac <= 0.75, (stays, rounds, frac)
        print("wxshift distribution OK: %d/%d stays (%.2f, expected ~0.60)"
              % (stays, rounds, frac))
    finally:
        d.close()


def _wait_staged_event(d, ticks=1500):
    """March (pressing B at checkpoint menus) until a road event stages
    (pool frequency is expected to be forced to 255 by the caller).
    Returns the staged g_travel_event index."""
    for _ in range(ticks):
        if d.screen() == SCREEN_JOURNEY and \
                tbyte(d, "g_travel_event") != 0xFF:
            return tbyte(d, "g_travel_event")
        if tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=12)  # dismiss WAKE/loot, keep marching
            continue
        if _idle_cursor(d) is not None:
            d.press("b", settle=8)
        else:
            d.tick(1)
    assert False, (d.screen(), travel_phase(d),
                   tbyte(d, "g_travel_event"), d.rows())


def _dismiss_staged(d):
    """Resolve a staged choice event with its default option and dismiss
    the result message (choice events only: no battles staged here)."""
    assert d.wait_for(lambda: tbyte(d, "g_travel_msg") != 0
                      or is_marching(d), ticks=600), d.rows()
    for _ in range(600):
        if tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=12)
        elif tbyte(d, "g_travel_event") == 0xFF:
            break
        else:
            d.press("a", settle=12)
    assert tbyte(d, "g_travel_event") == 0xFF, \
        (tbyte(d, "g_travel_event"), d.rows())


def test_wxgate():
    """Weather-gated events: with the pool forced to [strange_fog,
    wild_berries], CLEAR stages only the berry haul (fog-gated event
    inadmissible) and FOG stages only the fog event."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        fog_idx = _event_index("strange_fog")
        berry_idx = _event_index("wild_berries")
        s_route = d.r.sym.wram("s_route")
        _fq, _fn, _fe, _fw = _foot_offsets(d)
        # Pool: exactly the two gated events; every step stages one.
        d.pb.memory[_fq] = 255
        d.pb.memory[_fn] = 2
        d.pb.memory[_fe] = fog_idx
        d.pb.memory[_fe + 1] = berry_idx
        d.pb.memory[_fw] = 10
        d.pb.memory[_fw + 1] = 10
        # Plenty of rations: no starve ambush, no low-prov merchant.
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 30000)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        # Latched CLEAR: the stay roll can never switch it mid-test.
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.tick(2)
        _stage_checkpoint(d)
        assert _wait_staged_event(d) == berry_idx, \
            (tbyte(d, "g_travel_event"), fog_idx, berry_idx)
        assert d.wait_for(lambda: d.text_has("BERRY BUSHES"), ticks=300), d.rows()
        _dismiss_staged(d)
        # Same pool under FOG: only the fog event is admissible.
        _stage_checkpoint(d)
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 7
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.tick(2)
        assert _wait_staged_event(d) == fog_idx, \
            (tbyte(d, "g_travel_event"), fog_idx, berry_idx)
        assert d.wait_for(lambda: d.text_has("FOG CLOSES IN"), ticks=300), d.rows()
        _dismiss_staged(d)
        print("wxgate OK: CLEAR stages wild_berries, FOG stages strange_fog")
    finally:
        d.close()


def test_wxempty():
    """Empty admissible pool: with the pool forced to a single
    fog-gated event under latched RAIN, every step stages nothing and
    the march resumes instead of losing the menu (no stuck state).
    A second leg zeroes the climate so the roll sticks at NONE and
    pins the strict path the same way."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        fog_idx = _event_index("strange_fog")
        s_route = d.r.sym.wram("s_route")
        _fq, _fn, _fe, _fw = _foot_offsets(d)
        d.pb.memory[_fq] = 255
        d.pb.memory[_fn] = 1
        d.pb.memory[_fe] = fog_idx
        d.pb.memory[_fw] = 10
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 30000)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        # Latched RAIN: the fog event is inadmissible, so the pool
        # sums to zero on every step.
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.tick(2)
        _stage_checkpoint(d)
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        for _ in range(600):
            if tbyte(d, "g_travel_msg") == MSG_CAMPED:
                d.press("a", settle=12)  # dismiss CAMPED into the camp menu
                continue
            if _idle_cursor(d) is not None:
                assert camp_sleep(d) == "dawned", d.rows()
            else:
                d.tick(6)
                if tbyte(d, "g_travel_msg") == MSG_CAMPED:
                    continue  # camp reached mid-tick; dismiss next round
            assert d.weather() == 1, d.weather()
            assert tbyte(d, "g_travel_event") == 0xFF, tbyte(d, "g_travel_event")
            assert tbyte(d, "g_travel_msg") == 0, tbyte(d, "g_travel_msg")
            if tbyte(d, "g_travel_left") < 20:
                break
        assert 0 < tbyte(d, "g_travel_left") < 20, tbyte(d, "g_travel_left")
        # NONE leg: zero the whole climate so the open roll stays NONE.
        # The strict path admits only ungated events, so the fog-gated
        # pool still stages nothing (this also covers the corrupt-weather
        # branch: travel_wx_mode shares one strict arm for NONE and
        # >= COUNT, and every step re-rolls corrupt weather through the
        # same open pick, so NONE is the only sticky strict state).
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.tick(2)
        _stage_checkpoint(d)
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        for _ in range(600):
            if tbyte(d, "g_travel_msg") == MSG_CAMPED:
                d.press("a", settle=12)  # dismiss CAMPED into the camp menu
                continue
            if _idle_cursor(d) is not None:
                assert camp_sleep(d) == "dawned", d.rows()
            else:
                d.tick(6)
                if tbyte(d, "g_travel_msg") == MSG_CAMPED:
                    continue  # camp reached mid-tick; dismiss next round
            assert d.weather() == 0xFF, d.weather()
            assert tbyte(d, "g_travel_event") == 0xFF, tbyte(d, "g_travel_event")
            assert tbyte(d, "g_travel_msg") == 0, tbyte(d, "g_travel_msg")
            if tbyte(d, "g_travel_left") < 20:
                break
        left = tbyte(d, "g_travel_left")
        assert 0 < left < 20, left
        print("wxempty OK: no admissible event, the march resumes")
    finally:
        d.close()


def test_loop_economy():
    """Honest-economy loop: no provisions pokes.  Fresh hero walks the
    full field -> town -> desolate -> field loop, stocking up at each
    roadside merchant and hunting/camping on the road.  Arrival
    alive proves the tuned economy funds the loop."""
    d = D()
    try:
        # Field merchant first: lean start, buy 6 for the 2-day leg.
        # Pin the RNG seed so ROM/BSS size shifts never perturb DIV entropy
        # (zero resource/stat pokes: the economy itself is tested honestly).
        boot_to_merchant(d)
        _poke_u16(d, "g_rng_state", 1)
        d.press("down", settle=20)  # bump the merchant: shop opens
        wait_shop(d)
        _buy_provisions(d, 6)
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)  # leave, hero unmoved
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        # Walk to the signpost and GO (overview only, no shopping).
        d.press("left", settle=20)
        d.press("left", settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("down", settle=20)  # bump the signpost: board opens
        wait_board(d)
        board_go_walk(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_PORT_TOWN, "field->town")
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("loop-econ: reached town with %d prov %dG" % (d.prov(), d.gold()))
        # Town merchant at (3,8): stock up, then the signpost GO.
        _settle_overworld(d)
        d.press("right", settle=14)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (3, 7), st
        d.press("down", settle=14)  # bump the merchant: shop opens
        wait_shop(d)
        _route_price = d.pb.memory[d.r.sym.wram("s_route")
                                   + _SROUTE["provisions_price"]]
        if d.gold() >= _route_price:
            _buy_all_provisions(d)
        print("loop-econ: stocked at town: %d prov %dG" % (d.prov(), d.gold()))
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)  # leave, hero unmoved
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        # East into the (5,7) signpost (retry: a press in the blank
        # redraw frames is lost).
        for _ in range(6):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        wait_board(d)
        board_go_walk(d)
        wait_idle(d)
        st = _walk_leg_econ(d, SCENE_ACT2_SWAMP, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("loop-econ: reached desolate with %d prov %dG" % (d.prov(), d.gold()))
        # Desolate merchant at (4,16): stock up, then the signpost GO.
        _settle_overworld(d)
        d.press("up", settle=14)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 16), st
        d.press("left", settle=14)  # bump the merchant: shop opens
        wait_shop(d)
        _route_price = d.pb.memory[d.r.sym.wram("s_route")
                                   + _SROUTE["provisions_price"]]
        if d.gold() >= _route_price:
            _buy_all_provisions(d)
        print("loop-econ: stocked at desolate: %d prov %dG" % (d.prov(), d.gold()))
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)  # leave, hero unmoved
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        for _ in range(6):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("up", settle=14)  # bump the signpost: board opens
        wait_board(d)
        board_go_walk(d)
        wait_idle(d)
        st = _walk_leg_econ(d, SCENE_ACT2_FIELD, "desolate->field")
        assert (st["player_x"], st["player_y"]) == (5, 7), st
        print("loop-econ OK: closed the loop alive with %d prov %dG"
              % (d.prov(), d.gold()))
    finally:
        d.close()


def test_port_town():
    """Extended 2x2 Port Town (harbor SE + west quarter SW + north gate NW
    + north docks NE) + Smuggler Wizard quest (smuggler tunnel -> desolate
    kobold camp with 4 kobolds -> liquor chest + rescued mayor-sprite
    follower -> return to docks wizard)."""
    def oam(d, slot):
        base = 0xC000 + slot * 4
        return tuple(d.pb.memory[base + i] for i in range(4))

    def clear_post_battle(d):
        for _ in range(5):
            if d.screen() == SCREEN_OVERWORLD:
                return
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "failed battle en route"
            d.tick(6)
        _settle_overworld(d)

    def walk_to(d, tx, ty, max_steps=80):
        steps = 0
        while steps < max_steps:
            if d.screen() == SCREEN_BATTLE:
                clear_post_battle(d)
                continue
            st = d.scene()
            x, y = st["player_x"], st["player_y"]
            if (x, y) == (tx, ty):
                return st
            steps += 1
            if x < tx:
                d.press("right", settle=12)
            elif x > tx:
                d.press("left", settle=12)
            elif y < ty:
                d.press("down", settle=12)
            else:
                d.press("up", settle=12)
        if d.screen() == SCREEN_BATTLE:
            clear_post_battle(d)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (tx, ty), (
            "walk_to(%d,%d) stopped at (%d,%d)" % (tx, ty, st["player_x"], st["player_y"]))
        return st

    def read_dialogue(d, expected_screen=SCREEN_OVERWORLD):
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE, ticks=120), (
            d.screen(), d.rows())
        pages = []
        for _ in range(12):
            d.tick(8)
            pages.append("\n".join(r for r in d.rows() if r.strip()))
            if d.screen() != SCREEN_DIALOGUE:
                break
            d.press("a", settle=18)
        assert d.wait_for(lambda: d.screen() == expected_screen, ticks=120), d.screen()
        return "\n".join(pages)

    d = D()
    try:
        # 1. Demo boots directly in Port Town Harbor Plaza (2,7) facing RIGHT
        boot_to_overworld(d)
        _settle_overworld(d)
        # 2. Impossible to travel before freeing the drinking-buddy Smuggler
        walk_to(d, 4, 7)
        d.press("right", settle=18)
        txt = read_dialogue(d)
        assert "Roads are sealed" in txt and "Docks wizard" in txt, txt
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        assert d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN, d.scene()
        assert not d.r.flag(STORY_FLAG_SMUGGLER_RESCUED)
        # 3. Walk back west across Harbor Plaza into West Quarter (SW, scene 57)
        walk_to(d, 2, 7)
        for _ in range(6):
            if d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN_WEST:
                break
            d.press("left", settle=14)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN_WEST, st
        assert (st["player_x"], st["player_y"]) == (18, 6), st
        # Talk to Wizard at (14,3)
        walk_to(d, 14, 4)
        d.press("up", settle=18)
        txt = read_dialogue(d)
        assert "Kobold siege" in txt, txt
        # Walk down to beach and talk to Town Dog at (7,11)
        walk_to(d, 10, 4)
        walk_to(d, 10, 11)
        walk_to(d, 8, 11)
        d.press("left", settle=18)
        txt = read_dialogue(d)
        assert "Woof!" in txt, txt
        # Return up ladder and walk north into North Gate (NW, scene 58)
        walk_to(d, 10, 11)
        walk_to(d, 10, 6)
        walk_to(d, 8, 6)
        for _ in range(10):
            if d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN_GATE:
                break
            d.press("up", settle=14)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN_GATE, st
        assert (st["player_x"], st["player_y"]) == (8, 16), st
        # Walk to left Main Gate guard at (9,2) and bump
        walk_to(d, 9, 3)
        d.press("up", settle=18)
        txt = read_dialogue(d)
        assert "We cannot let you" in txt, txt
        assert "pass. The town is" in txt, txt
        assert "under siege by the" in txt, txt
        assert "Kobold" in txt and "Revolutionary" in txt, txt
        assert "Guard, it's too" in txt and "dangerous." in txt, txt
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN_GATE, st
        assert (st["player_x"], st["player_y"]) == (9, 3), st
        # Walk to right Main Gate guard at (10,2) and bump
        walk_to(d, 10, 3)
        d.press("up", settle=18)
        txt2 = read_dialogue(d)
        assert "We cannot let you" in txt2 and "Revolutionary" in txt2, txt2
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN_GATE, st
        assert (st["player_x"], st["player_y"]) == (10, 3), st
        # Talk to Mayor at (4,9) (step south first to clear barrel at (8,3))
        walk_to(d, 10, 9)
        walk_to(d, 5, 9)
        d.press("left", settle=18)
        txt = read_dialogue(d)
        assert "Welcome to Port" in txt, txt
        # Walk east into North Docks (NE, scene 59)
        walk_to(d, 17, 9)
        for _ in range(6):
            if d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN_DOCKS:
                break
            d.press("right", settle=14)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN_DOCKS, st
        assert (st["player_x"], st["player_y"]) == (1, 9), st
        # Talk to Harbormaster at (12,7)
        walk_to(d, 11, 9)
        walk_to(d, 11, 7)
        d.press("right", settle=18)
        txt = read_dialogue(d)
        assert "Ships still sneak" in txt, txt
        # Part B: Smuggler Wizard stands on top of floor stairs (2,14) until YES accepted
        walk_to(d, 10, 14)
        walk_to(d, 3, 14)
        assert not d.r.flag(STORY_FLAG_SMUGGLER_ACCEPTED)
        # Bumping (2,14) and choosing NO leaves him on the stairs
        d.press("left", settle=18)
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE, ticks=120)
        for _ in range(8):
            if d.text_has("Help me out?"):
                break
            d.press("a", settle=18)
        assert d.text_has("Help me out?"), d.rows()
        d.press("right", settle=14)
        d.press("a", settle=18)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=120)
        assert not d.r.flag(STORY_FLAG_SMUGGLER_ACCEPTED)
        # Bumping (2,14) again and choosing YES moves him to (3,13)
        d.press("left", settle=18)
        txt = read_dialogue(d)
        assert "Kobold" in txt and "liquor" in txt and "Help me out?" in txt, txt
        assert d.r.flag(STORY_FLAG_SMUGGLER_ACCEPTED)
        # Enter uncovered floor stairs at (2,14) -> Smuggler Tunnel (scene 60)
        scene_tunnel = _scene_id("act2_port_tunnel")
        scene_camp = _scene_id("act2_port_kobold_camp")
        for _ in range(4):
            if d.scene()["scene_id"] == scene_tunnel:
                break
            d.press("left", settle=20)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == scene_tunnel, st
        assert (st["player_x"], st["player_y"]) == (2, 13), st
        # Traverse underground tunnel to northeast stairs (17,2)
        walk_to(d, 2, 11)
        walk_to(d, 10, 11)
        walk_to(d, 10, 5)
        walk_to(d, 17, 5)
        walk_to(d, 17, 3)
        for _ in range(4):
            if d.scene()["scene_id"] == scene_camp:
                break
            d.press("up", settle=20)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == scene_camp, st
        assert (st["player_x"], st["player_y"]) == (2, 14), st
        assert d.r.world_hostile_count(WORLD_TILESET_DESOLATE) == 4, (
            d.r.world_hostile_count(WORLD_TILESET_DESOLATE))
        # Walk to Kobold Hard Liquor chest at (16,3) (route clear of rocks at y=15)
        walk_to(d, 2, 15)
        walk_to(d, 15, 15)
        walk_to(d, 15, 3)
        d.press("right", settle=18)
        txt = read_dialogue(d)
        assert "Hard Liquor" in txt and "secret recipe" in txt, txt
        assert d.r.flag(STORY_FLAG_KOBOLD_LIQUOR)
        # Rescue captured Smuggler drinking buddy at (4,3) (route along y=5 clear of rocks/campfires)
        walk_to(d, 15, 5)
        walk_to(d, 5, 5)
        walk_to(d, 5, 3)
        d.press("left", settle=18)
        txt = read_dialogue(d)
        assert "saved me" in txt and "to town safely!" in txt, txt
        assert d.r.flag(STORY_FLAG_SMUGGLER_RESCUED)
        assert not d.r.flag(STORY_FLAG_SMUGGLER_DONE)
        # Step away and verify OAM slot 0 trails behind with yellow wizard sprite (tile 119, pal 1)
        # and alternates with the 1px-lower bob frame (tile 95) while walking.
        import re as _re
        _ww_text = open(os.path.join(os.path.dirname(__file__), "..", "src", "gfx", "wizard_walk_tile.h")).read()
        _ww_want = [int(x, 16) for x in _re.findall(r"0x([0-9A-Fa-f]{2})", _ww_text)]
        assert len(_ww_want) == 16, f"unexpected wizard_walk_tile.h len={len(_ww_want)}"
        _ww_got = [d.pb.memory[0x8000 + 95 * 16 + i] for i in range(16)]
        assert _ww_got == _ww_want, (_ww_got, _ww_want)
        seen_flw_tiles = set()
        for _btn in ("down", "right", "right", "right", "left", "left", "left", "up"):
            d.pb.button(_btn)
            for _ in range(10):
                d.pb.tick(1)
                _f = oam(d, 0)
                if _f[0] != 0:
                    assert (_f[3] & 7) == 1, ("expected pal 1 on wizard follower", _f)
                    seen_flw_tiles.add(_f[2])
            d.pb.button_release(_btn)
            d.tick(2)
        assert {119, 95} <= seen_flw_tiles, (
            "expected wizard follower to alternate tiles 119 and 95 while walking", seen_flw_tiles)
        walk_to(d, 5, 4)
        walk_to(d, 6, 4)
        flw = oam(d, 0)
        assert flw[0] != 0 and flw[2] == 119 and (flw[3] & 7) == 1, (
            "expected yellow wizard OW follower in OAM[0]", flw)
        # Return through camp exit (2,14) -> tunnel (17,2) -> docks (2,14)
        walk_to(d, 5, 15)
        walk_to(d, 2, 15)
        for _ in range(4):
            if d.scene()["scene_id"] == scene_tunnel:
                break
            d.press("up", settle=20)
        _settle_overworld(d)
        assert d.scene()["scene_id"] == scene_tunnel, d.scene()
        walk_to(d, 17, 5)
        walk_to(d, 10, 5)
        assert oam(d, 0)[0] != 0 and oam(d, 0)[2] == 119 and (oam(d, 0)[3] & 7) == 1, oam(d, 0)
        walk_to(d, 10, 11)
        walk_to(d, 2, 11)
        walk_to(d, 2, 12)
        for _ in range(4):
            if d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN_DOCKS:
                break
            d.press("down", settle=20)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN_DOCKS, st
        assert (st["player_x"], st["player_y"]) == (2, 14), st
        # Turn in BOTH buddy & Kobold hard liquor to Old Wizard at (3,13)
        walk_to(d, 3, 14)
        assert oam(d, 0)[0] != 0 and oam(d, 0)[2] == 119 and (oam(d, 0)[3] & 7) == 1, oam(d, 0)
        gold_before = d.gold()
        d.press("up", settle=18)
        txt = read_dialogue(d)
        assert "My buddy AND real" in txt and "100G" in txt, txt
        assert "SMUGGLER:" in txt, txt
        assert "Now we're safe" in txt and "teach you" in txt, txt
        assert "Buy PROV" in txt and "Harbor" in txt, txt
        assert "HUNT for food" in txt and "STUDY, RAID" in txt, txt
        assert d.r.flag(STORY_FLAG_SMUGGLER_DONE)
        assert d.gold() == gold_before + 100, (gold_before, d.gold())
        # After completion, buddy stands reunited beside the Wizard in OAM[0]
        d.tick(4)
        flw_done = oam(d, 0)
        assert flw_done[0] != 0 and flw_done[2] == 119 and (flw_done[3] & 7) == 1, flw_done
        # Walk south down the pier back into Harbor Plaza (SE, scene 55)
        walk_to(d, 10, 14)
        walk_to(d, 10, 7)
        for _ in range(14):
            if d.scene()["scene_id"] == SCENE_ACT2_PORT_TOWN:
                break
            d.press("down", settle=14)
        _settle_overworld(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_PORT_TOWN, st
        assert (st["player_x"], st["player_y"]) == (10, 1), st
        # 4. Now travel is unlocked: use Port Town Signpost -> Swamp -> Village -> Mayor
        walk_to(d, 10, 7)
        walk_to(d, 6, 7)
        for _ in range(4):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("left", settle=14)
        wait_board(d)
        assert d.text_has("SWAMP"), d.rows()
        open_board_go(d)
        select_foot(d)
        st = _walk_until_scene(d, SCENE_ACT2_SWAMP, "port_town->swamp")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        _settle_overworld(d)
        # Travel from Swamp -> Village
        _poke_provisions(d, 80)
        for _ in range(4):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("up", settle=14)
        wait_board(d)
        assert d.text_has("VILLAGE"), d.rows()
        open_board_go(d)
        select_foot(d)
        st = _walk_until_scene(d, SCENE_VILLAGE_AREA, "swamp->village")
        assert (st["player_x"], st["player_y"]) == (6, 16), st
        _settle_overworld(d)
        # Talk to Village Mayor at (9,15) -> demo complete -> SCREEN_ENDING
        walk_to(d, 8, 16)
        walk_to(d, 8, 15)
        d.press("right", settle=18)
        txt = read_dialogue(d, expected_screen=SCREEN_ENDING)
        assert "Swamp to reach" in txt and "Demo complete!" in txt, txt
        assert d.wait_for(lambda: d.text_has("THE END"), ticks=120), d.rows()
        assert d.text_has("beating the demo!"), d.rows()
        assert d.text_has("RESTART"), d.rows()
        print("port_town OK: full demo flow (Port Town -> Smuggler -> Swamp -> Village Mayor -> Ending) verified")
    finally:
        d.close()


MODES = {
    "ambush": test_ambush,
    "help": lambda: test_help(True),
    "ignore": lambda: test_help(False),
    "defeat": test_defeat,
    "unprepared": test_unprepared,
    "robbed_dup": test_robbed_duplicates,
    "faint": test_faint_all,
    "flee": test_flee,
    "premium": test_premium,
    "supply": test_supply,
    "gear": test_gear,
    "hero": test_gear_hero,
    "wear": test_gear_wear,
    "broke": test_gear_broke,
    "repair": test_gear_fix,
    "fog": test_gear_fog,
    "limits": test_shop_limits,
    "forecast": test_wx_forecast,
    "board": test_board_forecast,
    "starve": test_starve,
    "nogold": test_nogold,
    "days": test_days,
    "events": test_events,
    "risk": test_risk,
    "camp": test_camp,
    "camp_decisions": test_camp_decisions,
    "camp_continue": test_camp_continue,
    "night": test_night,
    "merchant": test_merchant,
    "morning": test_morning,
    "raid_flee": test_raid_flee,
    "tick": test_tick,
    "rough": test_rough,
    "acts": test_acts,
    "ruins": test_ruins,
    "ruins_ignore": test_ruins_ignore,
    "weather": test_weather,
    "wxshift": test_wxshift,
    "wxgate": test_wxgate,
    "wxempty": test_wxempty,
    "loop": test_loop_economy,
    "port_town": test_port_town,
    "fixes": test_fixes,
    "full": test_full,
}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "full"
    MODES.get(mode, test_full)()
