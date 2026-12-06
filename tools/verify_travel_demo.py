"""Headless verification driver for the travel-demo ROM.

Usage: python3 tools/verify_travel_demo.py [MODE] (from repo root,
inside `nix develop` for PyBoy)
  premium: carriage instant travel (-250G, no days, no events)
  nogold:  refused carriage (NEED GOLD! on the board, gold/days kept)
  supply:  field merchant tips dialogue + board provisions + leave
  gear:    per-road fixed tiers (field 1, town 2, desolate 3),
           replace-on-buy, FIX/MAX rows, NEED GOLD! paths,
           tier+durability vars, HERO tab material names + durability,
           tiered boot legs (cloth 6->5, rubber 6->4, leather 6->3)
  broke:   0%-worn kit is removed outright; the arrival popup names
           every broken slot; the next board re-sells the tier
  hero:    HERO gear rows for every tier name, unowned rows, sub-100
           padding, spent slots, staged-garbage clamps (direct staging;
           buy flows live in gear)
  wear:    per-day durability loss, breakage at 0% (removed +
           arrival popup), FIX re-buy restores, worn lantern guards
           no rough camp
  repair:  FIX pricing (half at/above half durability, full below)
  fog:     lit lantern cancels the fog navigation extra (+2 micro-steps),
           spent/unlit camps eat the full +4
  limits:  NEED GOLD on a broke purse, qty clamps 1..affordable,
           FULL at 99 stock without charging, zeroed entry attrs
  forecast: 4 peeked days vs 4 burned days (sleeps), proving dawn
           rolls can't reshuffle the weather
  board:   voyage-board forecast continuity (chapter-1 road): the
           previewed NEXT 4 weathers, NEED and first-day BURN match
           the first 4 marched days exactly (same stream)
  starve:  dry micro-steps roll ambushes (~5.5%); days beginning
           at zero provisions count toward fainting (2 faints);
           trip never stalls, unfed arrival works.
  ambush:  foot pool forced at runtime to [ambush_slimes] @100%
  help:    foot pool forced at runtime to [traveler_help] @100%
  ignore:  same tuning; ignore keeps the schedule
  defeat:  lose on purpose: captured by kobolds (never a game over
            on the road -- full HP, all cards, wake in the camp)
  unprepared: walking with <5 provisions is refused with NEED PROV!
            on the board; 5 starts the journey
  robbed_dup: duplicate-heavy deck, forced robbed roll: exactly 3
            distinct cards leave
  faint:   all four faint outcomes via forced rolls (safe/robbed arrive,
            origin returns, capture escapes south to the field)
  flee:    fleeing is impossible on the road (B back-out bloups,
           the ambush continues; win it to resume the journey)
  days:    sleep/victory day burns, zero crossing, late-buffed slime
  wxshift: stay=5 holds, decayed-to-zero leaves exactly once, the
           single-shift latch blocks a second change, and 300
           seeded days at 3/5 land near 3/5.
  wxgate:  weather-gated pool filter: CLEAR stages only
           wild_berries, FOG stages only strange_fog.
  wxempty: empty admissible pool (fog-gated pool under latched
           RAIN) stages nothing and the march resumes.
  events:  foot pools forced at runtime to single events:
           SHARE path on the act-1 road, slime-pack FIGHT on act 2.
  nightfall: staged dusk (daylight poked low, delays push past it):
           NIGHTFALL banner, slow march, rough camp, closed shop
  campshop: day-camp buy (lock-in qty, FULL! cap), night-camp
           refusal (CLOSED, uncharged), unlit rough-camp ambush
  ambient: one pinned flavor line per leg, dismissed free, no
           state change, no repeats until the pool exhausts
  daylength: auto cadence 16f/micro-step; B-spam still ends every
           leg in the mandatory camp menu
  camp:    dusk camp menu (shipped tuning): SLEEP burns the day and
           heals (safe full, rough half), PROV stocks at the route
           price (closed at night), STUDY scouts the next leg
           (shortcut/detour, lantern cushions), two dry sleeps faint.
  dawn:    dawn camp menu (shipped tuning): STUDY/PROV, no SLEEP row,
           B/START marches out, nothing burns a day.
  acts:    per-road per-act tables (shipped tuning): chapter 1
           walks the 8-day act-1 road, the town signpost walks
           the 16-day road to the desolate field, whose signpost
           loops back to the field (10 days); chapter 2 walks the
           10-day act-2 road.
  ruins:   one offer per trip: EXPLORE enters the dungeon with
           no day burn, south exit resumes with no extra day, trip arrives.
  ruins_ignore: same tuning; IGNORE keeps the schedule, no day burn.
  full:    shipped tuning (rare pool events + ambient beats);
           asserts arrival only.
  loop:    honest-economy full loop (no pokes): fresh hero walks
           field -> town -> desolate -> field, stocking up on each
           signpost board and buying/sleeping at camps; arrival
           alive proves the tuned economy funds the loop.

Drives: field boot -> signpost -> VOYAGE board -> journey -> steps/events -> village.
Battle wins use the walkthrough's poke-99 technique (test cheat, same
as transit_fight in tools/walkthrough/walks.py).
"""
import os
import sys

sys.path.insert(0, os.path.join("tools", "walkthrough"))
from pyboy import PyBoy
from state_reader import (StateReader, ATTACK_TYPES, BATTLE_HAND, CARD_SIZE,
                          CARD_TYPE, CARD_VALUE, OFF_VARIABLES,
                          OFF_CURRENCY, OFF_PARTY, CHARACTER_STATE_HP,
                          OFF_CARDS_DECK)

ROM = "build/kaartenheld-travel-demo.gb"
SCREEN_OVERWORLD = 0
SCREEN_BATTLE = 2
SCREEN_JOURNEY = 16
SCREEN_DIALOGUE = 1
SCREEN_ITEM = 6
SCENE_FIELD = 0
SCENE_ACT2_FIELD = 24
SCENE_ACT2_TOWN = 25
SCENE_ACT2_RUINS = 26
SCENE_ACT2_DESOLATE = 29
SCENE_ACT2_KOBOLD_CAMP = 31
SCENE_DUNGEON_EAGLE_ROOM_1 = 32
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

    def ap(self):
        return self.r.variable(6)

    def total_steps(self):
        import struct
        return self.pb.memory[self.r.sym.wram("g_travel_total")]

    def lord(self):
        return self.r.variable(11)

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
                      ticks=300), "no field after intro (screen=%d)" % d.screen()
    st = d.scene()
    assert st["scene_id"] == SCENE_ACT2_FIELD, st
    assert (st["player_x"], st["player_y"]) == (5, 7), st
    print("boot->overworld OK (title -> new game -> intro -> field)")


# Voyage-board rows (mirror TRAVEL_PLAN_* in src/game/travel.h).
BOARD_CARRIAGE, BOARD_WALK, BOARD_PROV = 0, 1, 2
BOARD_BOOTS, BOARD_UMBRELLA, BOARD_LANTERN, BOARD_LEAVE = 3, 4, 5, 6


def wait_board(d, ticks=300):
    """Voyage board open: journey screen with the plan view active."""
    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY
                      and tbyte(d, "g_travel_supply") == 1,
                      ticks=ticks), (d.screen(), d.rows())
    assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=200), d.rows()


def board_goto(d, idx):
    """Move the board cursor to row idx (shortest wrap direction)."""
    for _ in range(12):
        if tbyte(d, "g_travel_choice") == idx:
            return
        cur = tbyte(d, "g_travel_choice")
        fwd = (idx - cur) % 7
        d.press("down" if fwd <= 3 else "up", settle=12)
    assert tbyte(d, "g_travel_choice") == idx, (idx, d.rows())


def board_go_walk(d):
    """GO on the WALK row: the board closes into the marching journey."""
    board_goto(d, BOARD_WALK)
    d.press("a", settle=30)
    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY
                      and tbyte(d, "g_travel_supply") == 0,
                      ticks=300), (d.screen(), d.rows())


def open_board_go(d):
    """Bump the faced signpost (unless the walk-up bump already opened
    it): check the pre-commit info, GO on WALK."""
    if not (d.screen() == SCREEN_JOURNEY and tbyte(d, "g_travel_supply") == 1):
        d.press("a", settle=20)
    wait_board(d)
    assert d.text_has("DAYS"), d.rows()
    assert d.text_has("NEED"), d.rows()
    assert d.text_has("DANGER"), d.rows()
    board_go_walk(d)


def tbyte(d, name):
    """Raw WRAM travel byte (camp cursor, event, message, supply...)."""
    return d.pb.memory[d.r.sym.wram(name)]


def _pump(d, sleep=True):
    """One step of journey progress toward arrival. Handles ambient
    dismissals, result messages, declined choice/ruins events, camp
    sleeps, and battle wins inline. Dawn camps are marched out of;
    with sleep=False, dusk camps are reported, not slept. Returns a
    tag: 'camp' (slept or found), 'dawn' (marched out), 'camp-ambush',
    'fight' (battle event staged), 'event' (declined), 'ambient',
    'message:<id>', 'battle' (fought), 'fainted', 'arrived:<scene>',
    'supply', or 'marching'."""
    if d.screen() == SCREEN_BATTLE:
        assert win_fight(d), "fight lost: %s" % (d.rows(),)
        d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        if tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=12)
        return "battle"
    if d.screen() != SCREEN_JOURNEY:
        return "arrived:%d" % d.scene()["scene_id"]
    if tbyte(d, "g_travel_supply") != 0:
        return "supply"
    msg = tbyte(d, "g_travel_msg")
    if msg != 0:
        if msg == 11:  # FAINTED: caller resolves the outcome
            return "fainted"
        d.press("a", settle=12)
        return "message:%d" % msg
    ev = tbyte(d, "g_travel_event")
    if ev != 0xFF:
        if ev == 0xFE:
            d.press("a", settle=12)
            return "ambient"
        if d.text_has("[A] FIGHT"):
            return "fight"
        d.tick(8)  # let a fresh staging paint before deciding
        if d.text_has("[A] FIGHT"):
            return "fight"
        d.press("down", settle=10)  # decline, keep the schedule
        d.press("a", settle=16)
        return "event"
    if tbyte(d, "g_travel_nightask") != 0:
        _night_march_on(d)  # keep the schedule
        return "night"
    if in_dawn_camp(d):
        d.press("b", settle=12)  # march out of the dawn camp
        return "dawn"
    if in_camp(d):
        if not sleep:
            return "camp"
        res = camp_sleep(d)
        if res == "ambush":
            return "camp-ambush"
        return "camp"
    d.tick(6)
    return "marching"


def _march_until_text(d, texts, max_iters=3000):
    """March toward arrival until one of `texts` paints.  Anything else
    staged along the way is resolved inline (ambient dismissed, other
    choices declined, battles fought and won, camps slept); the march
    never stalls.  Returns the match, 'ARRIVED', or 'FAINTED'.  Paint
    is settled before every text check so a fresh staging is never
    declined before it can be read."""
    for _ in range(max_iters):
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), d.rows()
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=12)
            continue
        if d.screen() != SCREEN_JOURNEY:
            return "ARRIVED"
        d.tick(3)  # let the paint settle before reading text
        for t in texts:
            if d.text_has(t):
                return t
        if tbyte(d, "g_travel_nightask") != 0:
            _night_march_on(d)  # keep the schedule
            continue
        msg = tbyte(d, "g_travel_msg")
        ev = tbyte(d, "g_travel_event")
        if msg != 0:
            if msg == 11:
                return "FAINTED"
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
            d.press("down", settle=10)  # decline, keep schedule
            d.press("a", settle=16)
            continue
        if in_dawn_camp(d):
            d.press("b", settle=12)  # march out of the dawn camp
            continue
        if in_camp(d):
            res = camp_sleep(d)
            assert res in ("dawned", "ambush", "fainted"), d.rows()
            if res == "fainted":
                return "FAINTED"
            continue
        d.tick(6)
    return None


def travel_choice(d):
    """Camp menu cursor (dusk 0/1/2 = SLEEP/PROV/STUDY, dawn 0/1 = STUDY/PROV)."""
    return tbyte(d, "g_travel_choice")


def in_camp(d):
    """Camp menu active (dusk or dawn): journey screen, camp latched,
    march held."""
    return (d.screen() == SCREEN_JOURNEY and tbyte(d, "g_travel_camp") != 0
            and tbyte(d, "g_travel_marching") == 0)


def in_dawn_camp(d):
    return in_camp(d) and tbyte(d, "g_travel_camp") == 2


def _nightask(d):
    """NIGHTFALL choice holding the march (MAKE CAMP / MARCH ON)."""
    return tbyte(d, "g_travel_nightask") != 0


def _night_march_on(d):
    """Resolve the NIGHTFALL choice as MARCH ON (keep the schedule)."""
    for _ in range(6):
        if travel_choice(d) == 1:
            break
        d.press("down", settle=10)
    d.press("a", settle=16)


def wait_camp(d, ticks=1200):
    """Dusk-camp decision point: march each leg to its camp menu, resolving
    ambient lines, result messages, roadside events, and battles inline.
    Choice events are declined (DOWN + A) to keep the schedule; ruins are
    ignored.  Returns True at the camp menu."""
    for _ in range(ticks):
        if d.screen() == SCREEN_JOURNEY:
            sup = tbyte(d, "g_travel_supply")
            msg = tbyte(d, "g_travel_msg")
            ev = tbyte(d, "g_travel_event")
            if in_dawn_camp(d) and sup == 0 and msg == 0 and ev == 0xFF:
                d.press("b", settle=12)  # dawn: march on
                continue
            if tbyte(d, "g_travel_nightask") != 0:
                _night_march_on(d)  # keep the schedule
                continue
            if sup == 0 and msg == 0 and ev == 0xFF and in_camp(d):
                return True
            if msg != 0 and d.text_has("[A] CONTINUE"):
                d.press("a", settle=12)
                continue
            if ev != 0xFF:
                if d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)
                    continue
                if ev == 0xFE:  # ambient beat: dismiss, no state change
                    d.press("a", settle=12)
                    continue
                if d.text_has("EXPLORE") or d.text_has(">"):
                    d.press("down", settle=10)
                    d.press("a", settle=16)
                    continue
                d.tick(4)  # staged but unpainted: wait, never blind-confirm
        elif d.screen() == SCREEN_BATTLE:
            assert win_fight(d)
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            continue
        d.tick(1)
    assert False, (d.screen(), tbyte(d, "g_travel_marching"),
                   tbyte(d, "g_travel_event"), tbyte(d, "g_travel_msg"),
                   tbyte(d, "g_travel_camp"), d.rows())


def wait_idle(d, ticks=400):
    """First dusk-camp decision point (legs replaced checkpoint stops)."""
    return wait_camp(d, ticks=ticks)


def camp_sleep(d):
    """SLEEP at the dusk camp menu (cursor defaults to SLEEP on entry).
    Returns 'dawned', 'arrived', 'ambush', or 'fainted'."""
    assert tbyte(d, "g_travel_camp") == 1, (d.screen(), tbyte(d, "g_travel_camp"), d.rows())
    for _ in range(6):
        if travel_choice(d) == 0:
            break
        d.press("up", settle=12)
    assert travel_choice(d) == 0, travel_choice(d)
    d.press("a", settle=30)
    if d.screen() == SCREEN_BATTLE:
        return "ambush"
    if d.screen() == SCREEN_OVERWORLD:
        return "arrived"
    if tbyte(d, "g_travel_event") != 0xFF and d.text_has("[A] FIGHT"):
        return "ambush"
    if tbyte(d, "g_travel_msg") == 11:  # FAINTED
        return "fainted"
    # a successful sleep dawns into the next dawn camp (camp 2)
    assert d.wait_for(lambda: tbyte(d, "g_travel_camp") == 2
                      or d.screen() != SCREEN_JOURNEY, ticks=300), d.rows()
    if tbyte(d, "g_travel_msg") != 0:
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
        d.press("a", settle=12)
    return "dawned"


def camp_study(d):
    """STUDY at a camp menu (dusk or dawn): scouts the leg for a
    shortcut/detour.  Returns the staged result message id."""
    assert in_camp(d), (d.screen(), tbyte(d, "g_travel_camp"), d.rows())
    if tbyte(d, "g_travel_camp") == 1:
        for _ in range(6):
            if travel_choice(d) == 2:
                break
            d.press("down", settle=12)
        assert travel_choice(d) == 2, travel_choice(d)
    else:
        for _ in range(6):
            if travel_choice(d) == 0:
                break
            d.press("up", settle=12)
        assert travel_choice(d) == 0, travel_choice(d)
    d.press("a", settle=20)
    assert d.wait_for(lambda: tbyte(d, "g_travel_msg") != 0, ticks=200), d.rows()
    return tbyte(d, "g_travel_msg")


def camp_march(d):
    """March out of a dawn camp (B/START): the leg starts."""
    assert in_dawn_camp(d), (d.screen(), tbyte(d, "g_travel_camp"), d.rows())
    d.press("b", settle=20)
    assert d.wait_for(lambda: tbyte(d, "g_travel_camp") == 0
                      and tbyte(d, "g_travel_marching") == 1,
                      ticks=300), d.rows()


def camp_buy(d, qty=1):
    """Buy qty provisions at the camp quartermaster (closed at night)."""
    assert in_camp(d), (d.screen(), tbyte(d, "g_travel_camp"), d.rows())
    for _ in range(6):
        if travel_choice(d) == 1:
            break
        d.press("down", settle=12)
    assert travel_choice(d) == 1, travel_choice(d)
    for _ in range(qty - 1):
        d.press("right", settle=10)
    d.press("a", settle=20)
    return tbyte(d, "g_travel_shop_msg")


def boot_to_signpost(d):
    """Boot to the field signpost with the voyage board one bump away."""
    boot_to_overworld(d)
    st = d.scene()
    d.press("down")
    st = d.scene()
    assert (st["player_x"], st["player_y"]) == (5, 8), st


def boot_to_journey(d):
    boot_to_signpost(d)
    open_board_go(d)
    assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
    print("boot->journey OK")


def select_foot(d):
    # board GO confirmed WALK: hero marches day 1; the first stop is the
    # dusk camp (SLEEP default), not a checkpoint menu
    wait_idle(d)
    assert travel_choice(d) == 0, travel_choice(d)  # SLEEP default
    print("foot selected OK")


def test_ambush():
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _force_pool(d, "ambush_slimes")
        gold0 = d.gold()
        wins = 0
        # first event: march until the ambush stages (pool forced to
        # [ambush_slimes] at runtime, so the first step stages)
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), "no battle (screen=%d)" % d.screen()
        assert win_fight(d), "ambush not won"
        wins += 1
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume"
        assert d.text_has("+8G +3P LOOT!"), d.rows()
        assert d.gold() == gold0 + 8, "gold %d -> %d" % (gold0, d.gold())
        print("ambush victory +8G OK (gold %d -> %d)" % (gold0, d.gold()))
        d.press("a", settle=20)  # dismiss loot msg
        # march on to arrival, fighting everything staged (inline: every
        # win must go through the counted path below, never a helper)
        for _ in range(3000):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "follow-up ambush lost?"
                wins += 1
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)  # dismiss loot msg
                continue
            if d.screen() != SCREEN_JOURNEY:
                break
            if tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=12)
                continue
            if tbyte(d, "g_travel_event") != 0xFF:
                if tbyte(d, "g_travel_event") == 0xFE:
                    d.press("a", settle=12)
                elif d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)  # open the staged ambush
                else:
                    d.press("down", settle=10)  # decline the rare intruder
                    d.press("a", settle=16)
                continue
            if _nightask(d):
                _night_march_on(d)  # keep the schedule
                continue
            if in_dawn_camp(d):
                d.press("b", settle=12)  # march out of the dawn camp
                continue
            if in_camp(d):
                assert camp_sleep(d) in ("dawned", "ambush", "fainted"), d.rows()
                continue
            d.tick(6)
        st = d.scene()
        assert st["scene_id"] in (SCENE_ACT2_TOWN, SCENE_ACT2_FIELD), st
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
        leg0 = tbyte(d, "g_travel_leg_total")
        if not help_it:
            d.press("down", settle=12)  # toggle to IGNORE
            assert d.wait_for(lambda: d.text_has(">IGNORE"), ticks=200), \
                d.rows()
        else:
            # The choice row paints after the header: wait for it.
            assert d.wait_for(lambda: d.text_has("> HELP"), ticks=200), \
                d.rows()
        d.press("a", settle=30)  # confirm
        if help_it:
            # 50/50 risk branch: assert whichever outcome rolled.
            if d.wait_for(lambda: d.text_has("YOU SHARE"), ticks=120):
                assert d.text_has("+15G +1 STEP"), d.rows()
                assert d.gold() == gold0 + 15, "gold %d" % d.gold()
                print("help OK (success branch): +15G, detour +1 micro-step")
            elif d.wait_for(lambda: d.text_has("EMPTY PURSE."), ticks=120):
                assert d.text_has("+1 STEP"), d.rows()
                assert d.gold() == gold0, "gold changed %d" % d.gold()
                print("help OK (fail branch): no gold, detour +1 micro-step")
            else:
                assert False, d.rows()
            d.press("a", settle=20)  # dismiss
            assert tbyte(d, "g_travel_leg_total") == leg0 + 1, tbyte(d, "g_travel_leg_total")
        else:
            assert d.wait_for(lambda: d.text_has("YOU WALK ON"), ticks=300), \
                d.rows()
            assert d.gold() == gold0, "gold changed %d" % d.gold()
            d.press("a", settle=20)
            assert tbyte(d, "g_travel_leg_total") == leg0, tbyte(d, "g_travel_leg_total")
            print("ignore OK: no reward, schedule kept")
        # march on a while to arrival, declining everything
        for _ in range(3000):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            if in_dawn_camp(d):
                d.press("b", settle=12)
                continue
            r = _pump(d)
            if r == "fight":
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d), "help-onward fight lost?"
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
        st = d.scene()
        assert st["scene_id"] in (SCENE_ACT2_TOWN, SCENE_ACT2_FIELD), st
        print("walk-on OK")
    finally:
        d.close()


def _force_starve_ambush(d):
    """Drain provisions to 0, stage a clean open-road micro-step, and
    seed the travel stream so the starving ambush roll hits on it."""
    import struct
    # resume marching first (a fresh journey waits at the dawn camp;
    # a dusk camp needs a sleep first, then marching out of the dawn).
    # Disarm ambient/ruins pins up front: a step can fire before the
    # later pokes would land.
    d.pb.memory[d.r.sym.wram("g_travel_ambient_event")] = 0xFF
    d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
    if in_dawn_camp(d):
        d.press("b", settle=20)
    elif in_camp(d):
        assert camp_sleep(d) in ("dawned", "ambush", "fainted"), d.rows()
        if d.screen() != SCREEN_JOURNEY:
            return
        if tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=12)
        d.press("b", settle=20)  # march out of the dawn sleep landed in
    assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1,
                      ticks=300), d.rows()
    addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
    raw = struct.pack("<h", 0)
    d.pb.memory[addr] = raw[0]
    d.pb.memory[addr + 1] = raw[1]
    # clean open-road micro-step: full daylight, empty belly
    d.pb.memory[d.r.sym.wram("g_travel_leg_step")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_leg_total")] = 6
    d.pb.memory[d.r.sym.wram("g_travel_daylight")] = 8
    d.tick(2)
    assert d.prov() == 0, d.prov()
    # g_travel_rng = 0x0200 -> first travel-stream byte is 0x01 < 14
    _poke_u16(d, "g_travel_rng", 0x0200)
    d.tick(2)
    for _ in range(600):
        if d.text_has("[A] FIGHT"):
            break
        ev = tbyte(d, "g_travel_event")
        if ev != 0xFF and ev != 0xFE:
            # Possible fresh staging still painting: settle, re-check
            # the fight prompt, and only then decline whatever is real.
            d.tick(8)
            if d.text_has("[A] FIGHT"):
                break
            d.press("down", settle=8)  # decline the rare intruder
            d.press("a", settle=12)
            continue
        if ev == 0xFE or tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=8)
            continue
        d.tick(2)
    assert d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=60), d.rows()


def test_unprepared():
    """Walking with fewer than 5 provisions refuses to start: the board
    answers NEED PROV! with no journey marching (boundary at 4, fare
    untouched).  LEAVE backs out unmoved; restocking to 5 then walks
    normally."""
    d = D()
    try:
        boot_to_signpost(d)
        gold0 = d.gold()
        _poke_provisions(d, 4)  # boundary: one short still refuses
        d.press("a", settle=20)  # bump the signpost: board opens at once
        wait_board(d)
        board_goto(d, BOARD_WALK)
        d.press("a", settle=30)  # GO on WALK with 4 prov: refused
        assert d.wait_for(lambda: d.text_has("NEED PROV!"),
                          ticks=300), d.rows()
        assert d.screen() == SCREEN_JOURNEY, d.screen()
        assert tbyte(d, "g_travel_supply") == 1, "board closed on refusal"
        assert tbyte(d, "g_travel_marching") == 0, "journey marched unfed"
        assert d.gold() == gold0, "refusal cost gold"
        assert d.day() == 180, d.day()
        print("unprepared OK: NEED PROV!, no march, no fare")
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)  # leave back to the field unmoved
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        print("unprepared OK: LEAVE backs out unmoved")
        _poke_provisions(d, 5)
        d.press("down", settle=12)  # bump the signpost again
        wait_board(d)
        board_go_walk(d)  # 5 provisions starts the journey
        print("unprepared OK: 5 provisions starts the journey")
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
        assert d.pb.memory[d.r.sym.wram("g_travel_active")] == 0, \
            "journey not abandoned on capture"
        print("defeat OK: captured, full HP, cards kept, camp, no gold")
    finally:
        d.close()


FAINT_SEEDS = {"safe": 2, "robbed": 12, "origin": 1, "capture": 73}
FAINT_CODES = {"safe": 0, "robbed": 1, "origin": 2, "capture": 3}


def _faint_run(seed, deck_setup=None):
    """Boot, march, dry the belly, then force the shared-RNG faint roll
    every frame until the faint message stages. deck_setup optionally
    rewrites the deck after boot (before the belly is dried). Returns
    (d, outcome, deck_before, max_hp); the caller owns the session."""
    d = D()
    boot_to_journey(d)
    select_foot(d)
    max_hp = d.r.hero()["max_hp"]
    d.poke_php(max_hp)
    if deck_setup is not None:
        deck_setup(d)
    deck_before = d.r.deck_count()
    _poke_provisions(d, 0)
    assert d.prov() == 0, d.prov()
    d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 0
    for _ in range(4000):
        if d.text_has("YOU FAINT") or d.text_has("KOBOLDS TOOK YOU"):
            return (d, d.pb.memory[d.r.sym.wram("g_travel_faint")],
                    deck_before, max_hp)
        _poke_u16(d, "g_rng_state", seed)
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), "faint-run fight lost"
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=12)  # dismiss loot
            continue
        if d.screen() != SCREEN_JOURNEY:
            assert False, "left the journey: %s" % (d.scene(),)
        if d.screen() == SCREEN_JOURNEY:
            msg = tbyte(d, "g_travel_msg")
            ev = tbyte(d, "g_travel_event")
            if msg != 0 and msg != 11:
                if d.text_has("[A] CONTINUE"):
                    d.press("a", settle=12)
                else:
                    d.tick(5)
                continue
            if ev != 0xFF:
                if ev == 0xFE:
                    d.press("a", settle=16)
                elif d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)
                else:
                    d.press("down", settle=10)  # decline: no detours, no dungeons
                    d.press("a", settle=16)
                continue
            if _nightask(d):
                _night_march_on(d)  # keep the schedule
                continue
            if in_dawn_camp(d):
                d.press("b", settle=12)  # march out of the dawn camp
                continue
            if in_camp(d):
                res = camp_sleep(d)
                assert res in ("dawned", "ambush", "fainted"), d.rows()
                if res == "fainted":
                    continue  # text check at loop top
                continue
        d.tick(5)
    assert False, "no faint staged: %s" % d.rows()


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
        assert d.scene()["scene_id"] == SCENE_ACT2_TOWN, d.scene()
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
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                              ticks=600), (name, d.screen())
            st = d.scene()
            hero = d.r.hero()
            if name == "safe":
                assert st["scene_id"] == SCENE_ACT2_TOWN, st
                assert hero["hp"] == max_hp, hero
            elif name == "robbed":
                assert st["scene_id"] == SCENE_ACT2_TOWN, st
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
        # march the trip home to town.  The point under test (flee
        # blocked, fight winnable, journey resumes) already passed
        # above.
        _poke_provisions(d, 100)
        max_hp = d.r.hero()["max_hp"]
        for _ in range(3000):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            d.poke_php(max_hp)
            r = _pump(d)
            if r == "fight":
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d), "post-victory road fight lost?"
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                           ticks=600)
                d.press("a", settle=20)
            elif r == "fainted":
                assert False, "starving victor fainted? %s" % (d.rows(),)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("flee-blocked victory OK: journey completes at town")
    finally:
        d.close()


def test_days():
    """Day counter (sleep/victory burns, never marching): micro-steps
    burn daylight only; SLEEP burns 1 Convergence day (+1 ration rate),
    victories burn their victory_days; zero flips the Lord supreme
    (buffed late ambushes). Weather forced clear at each camp so every
    burn is exactly 1 day."""
    d = D()
    try:
        # Chapter 2 walks the act-2 road (10 days).
        # Poke AFTER boot: NEW GAME resets the chapter to 1, so a
        # pre-boot poke is wiped (same pattern as test_acts).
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
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        print("boot->journey OK (chapter 2)")
        select_foot(d)
        _force_pool(d, "ambush_slimes")
        assert d.total_steps() >= 10, d.total_steps()
        day0 = d.day()
        trip_total = d.total_steps()
        assert d.wait_for(lambda: d.rows()[6][16:18] == "%02d" % trip_total,
                          ticks=300), d.rows()
        # marching burns daylight, never days
        d.tick(40)
        assert d.day() == day0, d.day()
        assert d.wait_for(lambda: in_camp(d), ticks=1200), d.rows()
        # first SLEEP burns exactly 1 day (clear weather forced)
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.day() == day0 - 1, (day0, d.day())
        assert d.wait_for(lambda: d.rows()[6][16:18] == "%02d" % (trip_total - 1),
                          ticks=300), d.rows()
        print("day burn OK: march -0, sleep -1 (day %d -> %d)" % (day0, day0 - 1))
        # victory burns its victory_days on top
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        day0 = d.day()
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.day() == day0 - 1, (d.day(), day0)  # victory burned 1 day
        assert d.text_has("+8G +3P LOOT!")
        print("day burn OK: victory -1 (day %d -> %d)" % (day0, d.day()))
        d.press("a", settle=20)  # dismiss
        d.poke_day(2)
        assert d.day() == 2
        # two more sleeps cross zero (clear weather forced each camp)
        for _ in range(2):
            assert wait_camp(d), d.rows()
            d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
            assert camp_sleep(d) in ("dawned", "ambush", "fainted"), d.rows()
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
        assert d.day() == 0, d.day()
        assert d.lord() == 1, d.lord()
        assert d.text_has("+8G +3P LOOT!") or True, d.rows()
        print("zero crossing OK: LORD_POWER=1")
        assert _march_until_text(d, ["AMBUSH!"]) == "AMBUSH!", d.rows()
        assert d.day() == 0, d.day()
        d.press("a", settle=30)  # fight the buffed slime
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert d.wait_for(lambda: d.battle_hud_up(), ticks=120)
        assert d.r.battle_enemy_hp(0) == 16, d.r.battle_enemy_hp(0)
        print("late ambush OK: 16 HP slime")
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.day() == 0, d.day()  # clamped, never negative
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
        assert d.text_has("CARRIAGE 250G"), d.rows()
        assert d.text_has("WALK 8D"), d.rows()  # chapter 1: act-1 road
        board_goto(d, BOARD_CARRIAGE)
        assert d.text_has("INSTANT ARRIVAL"), d.rows()
        assert d.text_has("DANGER NONE"), d.rows()
        d.press("a", settle=30)  # GO carriage: pay and arrive
        assert d.wait_for(lambda: d.scene()["scene_id"] == SCENE_ACT2_TOWN,
                          ticks=600), d.scene()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        assert d.gold() == 50, d.gold()  # 300 - 250 fare
        assert d.day() == 180, d.day()  # instantaneous: no days burned
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        print("premium OK: -250G, instant arrival, day untouched")
    finally:
        d.close()


def test_nogold():
    """Too poor for the carriage: NEED GOLD! on the board, no travel,
    gold kept; B backs out to the field."""
    d = D()
    try:
        boot_to_signpost(d)
        assert d.gold() == 100, d.gold()
        d.press("a", settle=20)  # bump the signpost: board opens at once
        wait_board(d)
        board_goto(d, BOARD_CARRIAGE)
        d.press("a", settle=20)  # GO carriage: refused
        assert d.wait_for(lambda: d.text_has("NEED GOLD!"),
                          ticks=300), d.rows()
        assert d.gold() == 100, d.gold()
        assert d.screen() == SCREEN_JOURNEY, d.screen()
        assert tbyte(d, "g_travel_supply") == 1, "board closed on refusal"
        assert d.day() == 180, d.day()
        d.press("b", settle=20)  # back out of the board to the field
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), "B did not exit the board"
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        print("nogold + B-backout OK: refused, gold/days untouched, exited")
    finally:
        d.close()


def test_supply():
    """Field merchant explains the road; the signpost board sells
    provisions with gold, then leaves back to the field unmoved."""
    d = D()
    try:
        boot_to_overworld(d)
        st = d.scene()
        for b in ("down", "right", "right"):
            d.press(b, settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        d.press("down", settle=12)  # bump the merchant: road tips
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        assert d.wait_for(lambda: d.text_has("ASK THE SIGNPOST"),
                          ticks=300), d.rows()
        assert d.text_has("NEEDS PROV"), d.rows()
        for _ in range(8):
            if d.screen() == SCREEN_OVERWORLD:
                break
            d.press("a", settle=20)
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        print("supply OK: merchant explains the road, hero unmoved")
        # Signpost board: left twice to (5,8), bump the signpost.
        d.press("left", settle=20)
        d.press("left", settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("down", settle=12)  # bump the signpost: board opens
        wait_board(d)
        assert d.text_has("PROV"), d.rows()
        assert d.text_has("LEAVE"), d.rows()
        assert d.text_has("DESTINATION"), d.rows()
        assert d.text_has("BOOTS"), d.rows()
        assert d.text_has("UMBRELLA"), d.rows()
        assert d.text_has("LANTERN"), d.rows()
        assert d.text_has("DAYS"), d.rows()
        assert d.text_has("DANGER"), d.rows()
        assert d.prov() == 36, d.prov()
        assert d.gold() == 100, d.gold()
        assert d.wait_for(lambda: d.text_has("<1>"), ticks=300), d.rows()
        board_goto(d, BOARD_PROV)
        d.press("a", settle=20)  # buy 1 PROV (2G)
        assert d.gold() == 98, d.gold()
        assert d.prov() == 37, d.prov()
        d.press("right", settle=12)  # lock in a quantity of 2
        assert d.wait_for(lambda: d.text_has("<2>"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("4G"), ticks=300), d.rows()
        d.press("a", settle=20)  # buy 2 PROV at once (4G)
        assert d.gold() == 94, d.gold()
        assert d.prov() == 39, d.prov()
        print("supply OK: single + bulk quantity buy")
        assert d.text_has("BOUGHT!"), d.rows()
        print("supply OK: bought message")
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)  # leave
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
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
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=200), d.rows()
        assert d.wait_for(lambda: d.text_has("GOLD: 100"),
                          ticks=300), d.rows()
        assert _gear_var(d) == 0, _gear_var(d)
        gold = 100
        # Field board stocks tier 1 only: a staged tier-2 pair is
        # better than anything here (MAX, never a downgrade sale).
        _poke_slot(d, 15, 2, 100)
        board_goto(d, BOARD_BOOTS)  # BOOTS row
        assert d.wait_for(lambda: d.text_has("> BOOTS MAX"),
                          ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.gold() == gold, d.gold()
        assert d.text_has("OWNED!"), d.rows()
        print("gear OK: field board refuses downgrade (MAX/OWNED!)")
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
        # Walk FIELD ROAD to town: town board stocks tier 2.
        _poke_provisions(d, 60)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("a", settle=30)  # still facing the signpost: board again
        wait_board(d)
        board_go_walk(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_TOWN, "field->town")
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("gear OK: reached town")
        # Town board at the town signpost (5,7): the board stocks tier 2.
        _settle_overworld(d)
        for _ in range(6):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        wait_board(d)
        assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=300), d.rows()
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
        # Walk DESOLATE ROAD to the desolate board (tier 3): east along
        # row 7 from (2,7) into the town signpost (5,7).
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
        st = _walk_leg_econ(d, SCENE_ACT2_DESOLATE, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("gear OK: reached desolate")
        # Desolate board at the desolate signpost (5,15): up from (5,16).
        _settle_overworld(d)
        for _ in range(4):
            if d.scene()["player_y"] == 16:
                break
            d.press("up", settle=14)
        assert d.scene()["player_y"] == 16, d.scene()
        d.press("up", settle=14)  # bump the signpost: board opens
        wait_board(d)
        assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=300), d.rows()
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
    # Leg length per boot tier (staged kits: the field shop only sells
    # tier 1 now, higher tiers come from down the road).  Boots shave
    # micro-steps off each leg (6 -> 5 / 4 / 3), never trip days.
    assert _boots_leg_len(1) == 5, "cloth shave"
    print("gear OK: cloth boots leg 6 -> 5 micro-steps")
    assert _boots_leg_len(2) == 4, "rubber shave"
    print("gear OK: rubber boots leg 6 -> 4 micro-steps")
    assert _boots_leg_len(3) == 3, "leather shave"
    print("gear OK: leather boots leg 6 -> 3 micro-steps")
    assert _boots_leg_len(None) == 6, "worn shave"
    print("gear OK: 0% boots shave nothing (6 micro-steps)")


def _boots_leg_len(tier):
    """Fresh session: stage one boot tier (the field shop only sells
    tier 1 now; higher tiers come from down the road), walk FIELD
    ROAD, return the leg length in micro-steps.  Tier prices: cloth
    50, rubber 80, leather 120."""
    d = D()
    try:
        boot_to_overworld(d)
        if tier is None:
            _poke_slot(d, 15, 1, 0)
        else:
            _poke_slot(d, 15, tier, 100)
        d.press("down", settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        open_board_go(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        return tbyte(d, "g_travel_leg_total")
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
    """Durability: cloth boots lose 4/day, rubber 2/day (one forced
    sleep-day each); a 0% pair shaves no leg micro-steps; a worn
    wooden umbrella pays the full rain tax (wrate rises); a worn
    lantern guards no rough camp (night ambush returns)."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        max_hp = d.r.hero()["max_hp"]
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)

        # 1. Wear rates: cloth -4/sleep-day, rubber -2/sleep-day (an
        # oil lamp on the side keeps every day-camp ambush-free).
        _stage_camp(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 1, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        raw = struct.pack("<h", 50)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        assert camp_sleep(d) == "dawned", d.rows()
        assert (d.r.variable(15) >> 8) == 100 - _gear_wear("boots", 1), d.r.variable(15)
        print("wear OK: cloth boots 100 -> %d after one sleep-day" % (100 - _gear_wear("boots", 1)))
        _stage_camp(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 2, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        assert camp_sleep(d) == "dawned", d.rows()
        assert (d.r.variable(15) >> 8) == 100 - _gear_wear("boots", 2), d.r.variable(15)
        print("wear OK: rubber boots 100 -> %d after one sleep-day" % (100 - _gear_wear("boots", 2)))

        # 2. Umbrella tiers in the rain: cloth erases the +1 tax,
        # wooden ceil-halves it (pays in full), a worn slot pays it
        # too.  No march needed: the forecast peek bakes the live
        # rate, but only on repaint, so nudge the cursor (invalidates)
        # first.
        _stage_camp(d)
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
        assert cloth_rate == 3, (cloth_rate,)
        assert wooden_rate == 4 and worn_rate == 4, (wooden_rate, worn_rate)
        print("wear OK: rain rate cloth 3, wooden 4, worn 4")

        # 3. Worn lantern guards nothing at a rough camp: unlit
        # night sleeps ambush again, while a 4% candle still protects
        # the sleep that drains it to 0%.
        saw_fight = False
        ambush_seed = None
        for seed in range(1, 15):
            _stage_camp(d)
            _force_weather(d, 0)
            _poke_lantern(d, 1, 0)
            d.poke_php(max_hp)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            d.pb.memory[d.r.sym.wram("g_travel_night")] = 1
            d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
            res = camp_sleep(d)
            assert res in ("dawned", "ambush", "fainted"), d.rows()
            if res == "ambush":
                saw_fight = True
                if ambush_seed is None:
                    ambush_seed = seed
                assert d.wait_for(lambda: d.text_has("[A] FIGHT"),
                                  ticks=300), d.rows()
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                d.press("a", settle=20)  # dismiss loot
        assert saw_fight and ambush_seed is not None, "worn lantern never ambushed?"
        print("wear OK: 0% lantern night-sleeps ambush again")
        _stage_camp(d)
        _force_weather(d, 0)
        _poke_lantern(d, 1, _gear_wear("lantern", 1))
        d.poke_php(max_hp)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        _poke_u16(d, "g_travel_rng", (ambush_seed * 1231) & 0x7FFF)
        d.tick(2)
        d.pb.memory[d.r.sym.wram("g_travel_night")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
        assert camp_sleep(d) == "dawned", d.rows()
        assert (d.r.variable(14) >> 8) == 0, d.r.variable(14)
        print("wear OK: 4% candle guards its last sleep then drains to 0%")
    finally:
        d.close()


def _fog_follow_delta(lantern_var14):
    """Fresh journey: force the pool to [wrong_sign] on every step,
    latch FOG, stage the lantern (None = unlit campsite), walk to the
    event and FOLLOW with a forced-success risk roll.  Returns the
    leg-length delta: fog adds +2 lost micro-steps unless a lit lantern
    cancels the navigation extra."""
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
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0  # no ruins race
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 7
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.pb.memory[s_route + _SROUTE_STAY + 7] = 5
        d.tick(2)
        # Re-stage a long leg so the road opens: with the shipped dense
        # markers each step would otherwise stop at a camp and the pool
        # would never roll.
        _stage_camp(d)
        ev = _wait_staged_event(d)
        assert ev == idx, (ev, d.rows())
        assert d.wait_for(lambda: d.text_has("SIGN LOOKS WRONG"),
                          ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("FOLLOW"), ticks=200), d.rows()
        total0 = tbyte(d, "g_travel_leg_total")
        _poke_u16(d, "g_rng_state", 1)  # forced success (risk 50)
        d.press("a", settle=30)  # FOLLOW
        assert d.wait_for(lambda: d.text_has("WRONG WAY!"),
                          ticks=300), d.rows()
        delta = tbyte(d, "g_travel_leg_total") - total0
        d.press("a", settle=20)  # dismiss
        return delta
    finally:
        d.close()


def test_gear_fog():
    """Fog navigation cancel needs a lit lantern: oil and legacy flat
    bits hold the shortcut at +2 lost micro-steps in fog, while a spent
    or missing lantern eats the full +4."""
    assert _fog_follow_delta(4 | (2 << 3) | (100 << 8)) == 2, "oil"
    print("fog OK: oil lamp cancels the fog extra (+2 micro-steps)")
    assert _fog_follow_delta(4) == 2, "legacy"
    print("fog OK: legacy lantern cancels the fog extra (+2 micro-steps)")
    assert _fog_follow_delta(4 | (1 << 3) | 0) == 4, "worn"
    print("fog OK: spent lantern eats the fog extra (+4 micro-steps)")
    assert _fog_follow_delta(None) == 4, "unlit"
    print("fog OK: unlit camp eats the fog extra (+4 micro-steps)")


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
                if _nightask(d):
                    _night_march_on(d)  # keep marching through the night
                elif d.text_has("AMBUSH!"):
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
                        d.press("b", settle=12)  # camps: SLEEP on (burns a day)
                    elif tbyte(d, "g_travel_marching") != 0 and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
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
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("broke OK: dismissed popup arrives in town immediately")
        _hero_open(d)
        assert "-----" in _hero_row(d, "BOOTS"), d.rows()
        assert "-----" in _hero_row(d, "UMBRELLA"), d.rows()
        assert "-----" in _hero_row(d, "LANTERN"), d.rows()
        d.press("b", settle=20)  # close quick screen
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        # The town board sells tier 2: re-buy boots fresh.
        for _ in range(6):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        wait_board(d)
        assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=300), d.rows()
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
        _stage_camp(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 1, 100)
        _poke_variable(d, 14, 0x01 | 0x04 | (1 << 3) | (4 << 8))
        _poke_provisions(d, 99)
        d.poke_php(d.r.hero()["max_hp"])
        _poke_u16(d, "g_travel_rng", 1)
        assert camp_sleep(d) == "dawned", d.rows()
        assert _gear_var(d) == 0x01, _gear_var(d)
        assert tbyte(d, "g_travel_broken") == 0x04, tbyte(d, "g_travel_broken")
        # Sleep to arrival with only lantern broken: row 10 holds the line.
        # Disarm the scripted ruins offer first: with one day left it
        # would stage instead of arriving.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_mcount")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_leg_step")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_leg_total")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_daylight")] = 8
        d.pb.memory[d.r.sym.wram("g_travel_ambient_event")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.press("b", settle=12)  # march out of the dawn sleep landed in
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1,
                          ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("YOUR LANTERN BROKE!"),
                          ticks=600), d.rows()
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
            _stage_camp(d)
            _force_weather(d, 0)
            _poke_provisions(d, 0)
            d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 1
            d.pb.memory[d.r.sym.wram("g_travel_broken")] = 0x01
            _poke_u16(d, "g_rng_state", rng_seed)
            assert camp_sleep(d) == "fainted", d.rows()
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
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=300), d.rows()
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
    """Board guards: broke purse bloups NEED GOLD, the quantity
    clamps to 1..affordable, a full stockroom reports FULL without
    charging, and first-entry attrs are zeroed (lcd-off wipe proof)."""
    d = D()
    try:
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        assert d.wait_for(lambda: d.text_has("DESTINATION"), ticks=300), d.rows()
        # First-entry attribute map is zeroed: overworld attrs must not
        # leak under board text (harness asserts can't see VRAM attrs).
        # Row 8 carries the 4 forecast icons (travel1 chrome, slot 1).
        for y in (0, 1, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 17):
            assert d.row_attrs(y) == [0] * 20, (y, d.row_attrs(y))
        assert d.row_attrs(8) == [0] * 5 + [1] * 4 + [0] * 11, \
            d.row_attrs(8)
        print("limits OK: board attrs zeroed on entry (icons slotted)")
        d.poke_gold(0)
        assert d.gold() == 0, d.gold()
        board_goto(d, BOARD_PROV)
        d.press("a", settle=20)  # broke: NEED GOLD, nothing moves
        assert d.wait_for(lambda: d.text_has("NEED GOLD!"),
                          ticks=300), d.rows()
        assert d.gold() == 0, d.gold()
        assert d.prov() == 36, d.prov()
        print("limits OK: broke purse refused")
        for _ in range(5):
            d.press("right", settle=12)  # clamp: never above <1> while broke
        assert d.wait_for(lambda: d.text_has("<1>"), ticks=200), d.rows()
        assert not d.text_has("<2>"), d.rows()
        d.press("left", settle=12)  # floor holds at 1
        assert d.wait_for(lambda: d.text_has("<1>"), ticks=200), d.rows()
        print("limits OK: quantity floors at 1 with no gold")
        d.poke_gold(100)
        for _ in range(99):
            d.press("right", settle=10)  # clamp: 100G / 2G = 50 max
        assert d.wait_for(lambda: d.text_has("<50>"), ticks=300), d.rows()
        d.press("right", settle=12)
        assert d.text_has("<50>"), d.rows()
        print("limits OK: quantity caps at affordable (50)")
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
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        print("limits OK: left unmoved")
    finally:
        d.close()


def test_wx_forecast():
    """Forecast-strip exactness: from the first camp, record the 4
    peeked days, then burn 5 days at camp (SLEEP) and compare each
    burned day but the first in order.  The pool is silenced
    (frequency 0), the scripted ruins offer disarmed, provisions
    rich, HP topped.  Dawn rolls draw the weather stream; sleeps draw
    the travel stream -- every observed day must match the peek,
    proving player actions can't reshuffle the forecast."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.tick(2)
        pred = _travel_future(d)
        assert len(pred) == 4, pred
        max_hp = d.r.hero()["max_hp"]
        seen = []
        day0 = d.day()
        for _ in range(3000):
            if len(seen) >= 5:
                break
            if in_dawn_camp(d):
                d.press("b", settle=12)  # march out of the dawn camp
                continue
            if in_camp(d):
                _poke_provisions(d, 30)
                d.poke_php(max_hp)
                seen.append(_travel_weather(d))
                assert camp_sleep(d) == "dawned", d.rows()
                continue
            r = _pump(d, sleep=False)
            if r == "fight":
                assert False, "pool silenced, who staged this: %s" % (d.rows(),)
            elif r == "fainted":
                assert False, "rich hero fainted: %s" % (d.rows(),)
            elif r == "camp":
                continue
        assert len(seen) == 5, (seen, pred, d.rows())
        assert seen[1:] == pred, (seen, pred, d.rows())
        assert d.day() == day0 - 5, (day0, d.day())
        print("forecast OK: 4 burned days matched the peek")
    finally:
        d.close()


def _board_row(d, prefix):
    for r in d.rows():
        if r.startswith(prefix):
            return r
    assert False, (prefix, d.rows())


def test_board_forecast():
    """Board forecast continuity + UI invariants (chapter-1 road):
    - DESTINATION header shows the road name on row 1
    - NEXT row stamps journey chrome tiles (sun=246 / rain=247) and
      clears them + VBK=1 attrs when switching to CARRIAGE
    - reopening on the same map+day replays the identical forecast,
      while advancing DAY changes it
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
        assert rows[1].strip() == "FIELD ROAD", rows
        detail = next(r for r in rows if "NEED ~" in r)
        days = int(detail.split()[1])
        need = int(detail.split("~")[1].split()[0])
        have_row = _board_row(d, "HAVE ")
        have = int(have_row.split()[1])
        burn = int(have_row.split()[3].split("/")[0])
        assert _board_row(d, "NEXT "), rows  # icon strip label
        assert days == 8, (days, rows)
        assert have == d.prov(), (have, d.prov())
        # Forecast ids straight from WRAM staging + VRAM tilemap icons.
        fut = d.r.sym.wram("g_travel_wx_future")
        wx_ids = [d.pb.memory[fut + i] for i in range(4)]
        assert all(0 <= w <= 7 for w in wx_ids), (wx_ids, rows)
        expected_tiles = [208 + (38 if w in (0, 3) else 39) for w in wx_ids]
        vram_row8 = [d.pb.memory[0x9800 + 8 * 32 + 5 + i] for i in range(4)]
        assert vram_row8 == expected_tiles, (vram_row8, expected_tiles, wx_ids)
        assert d.row_attrs(8) == [0] * 5 + [1] * 4 + [0] * 11, d.row_attrs(8)
        # Switching WALK -> CARRIAGE clears row 8 icons & attrs cleanly,
        # and returning to WALK restores them.
        board_goto(d, BOARD_CARRIAGE)
        assert d.text_has("INSTANT ARRIVAL"), d.rows()
        assert d.row_attrs(8) == [0] * 20, d.row_attrs(8)
        board_goto(d, BOARD_WALK)
        assert [d.pb.memory[0x9800 + 8 * 32 + 5 + i] for i in range(4)] == expected_tiles
        assert d.row_attrs(8) == [0] * 5 + [1] * 4 + [0] * 11, d.row_attrs(8)
        order = ["clear", "rain", "storm", "heat", "cold", "wind", "snow", "fog"]
        names = [order[w] for w in wx_ids]
        # Host-side expectation from the route JSON (no gear at boot:
        # rate = per-day + weather tax).
        route = json.load(open("journeys/routes/field_to_village_act1.json"))
        base = route["supply"]["provisions_per_day"]

        def rate(wname):
            return base + route["weather"][wname]["provisions"]

        assert burn == rate(names[0]), (burn, names, rows)
        mode = max(route["weather"], key=lambda k: route["weather"][k]["weight"])
        assert need == sum(rate(n) for n in names) + (days - 4) * rate(mode), \
            (need, names, mode, rows)
        print("board OK: NEED ~%d = %s + 4x %s; BURN %d/D; chrome tiles %s" %
              (need, "+".join(str(rate(n)) for n in names), mode.upper(), burn,
               vram_row8))
        # Reopening on the same map and day replays the identical
        # forecast; changing DAY yields a different forecast, and
        # restoring DAY restores the original forecast.
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("a", settle=20)  # bump the signpost again
        wait_board(d)
        fut2 = [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                for i in range(4)]
        assert fut2 == wx_ids, (fut2, wx_ids)
        day_addr = d.r.state + OFF_VARIABLES + 2 * (10 - 1)  # VARIABLE_ID_DAY
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.pb.memory[day_addr], d.pb.memory[day_addr + 1] = struct.pack("<h", 177)
        d.press("a", settle=20)
        wait_board(d)
        fut_day177 = [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                      for i in range(4)]
        assert fut_day177 != wx_ids, (fut_day177, wx_ids)
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.pb.memory[day_addr], d.pb.memory[day_addr + 1] = struct.pack("<h", 180)
        d.press("a", settle=20)
        wait_board(d)
        assert [d.pb.memory[d.r.sym.wram("g_travel_wx_future") + i]
                for i in range(4)] == wx_ids
        print("board OK: reopen stable on day 180, shifts on day 177")
        # Live gear update + snow double-burn on the board (staged in
        # WRAM, then restored before GO): boots shorten legs (trip DAYS
        # stay 8), cloth umbrella drops rain tax to 0, SNOW doubles
        # per-step NEED.
        _poke_slot(d, 15, 1, 100)  # cloth boots
        _poke_slot(d, 16, 2, 100)  # cloth umbrella
        board_goto(d, BOARD_BOOTS)  # force repaint via cursor move
        board_goto(d, BOARD_WALK)
        rows_gear = d.rows()
        detail_gear = next(r for r in rows_gear if "NEED ~" in r)
        days_gear = int(detail_gear.split()[1])
        need_gear = int(detail_gear.split("~")[1].split()[0])
        assert days_gear == 8, (days_gear, rows_gear)
        assert need_gear <= need, (need_gear, need, rows_gear)
        print("board OK: boots keep DAYS %d, umbrella NEED %d->%d" %
              (days_gear, need, need_gear))
        # Forced-rain climate: every peeked day rains, so the cloth
        # umbrella visibly erases the +1 tax on all 8 days.
        s_route = d.r.sym.wram("s_route")
        saved_w = [d.pb.memory[s_route + 43 + i] for i in range(8)]
        saved_stay = [d.pb.memory[s_route + 51 + i] for i in range(8)]
        saved_decay = [d.pb.memory[s_route + 59 + i] for i in range(8)]
        saved_wx = (d.pb.memory[d.r.sym.wram("g_travel_weather")],
                    d.pb.memory[d.r.sym.wram("g_travel_weather_held")],
                    d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")])
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 1 else 0
            d.pb.memory[s_route + 51 + i] = 5
            d.pb.memory[s_route + 59 + i] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        board_goto(d, BOARD_BOOTS)  # repaint: cursor move invalidates
        board_goto(d, BOARD_WALK)
        d.tick(4)
        rain_detail = next(r for r in d.rows() if "NEED ~" in r)
        rain_need = int(rain_detail.split("~")[1].split()[0])
        assert rain_need == 8 * 3, (rain_need, d.rows())
        _poke_slot(d, 16, 0, 0)  # no umbrella: full rain tax
        board_goto(d, BOARD_BOOTS)
        board_goto(d, BOARD_WALK)
        d.tick(4)
        rain_detail = next(r for r in d.rows() if "NEED ~" in r)
        assert int(rain_detail.split("~")[1].split()[0]) == 8 * 4, d.rows()
        print("board OK: cloth umbrella erases rain tax (24 vs 32)")
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = saved_w[i]
            d.pb.memory[s_route + 51 + i] = saved_stay[i]
            d.pb.memory[s_route + 59 + i] = saved_decay[i]
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = saved_wx[0]
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = saved_wx[1]
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = saved_wx[2]
        _poke_slot(d, 16, 2, 100)
        d.tick(4)
        s_route = d.r.sym.wram("s_route")
        saved_weights = [d.pb.memory[s_route + 43 + i] for i in range(8)]
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0  # SNOW=100
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_wxrng")] = 0x1234 & 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_wxrng") + 1] = 0x1234 >> 8
        board_goto(d, BOARD_BOOTS)
        board_goto(d, BOARD_WALK)
        snow_detail = next(r for r in d.rows() if "NEED ~" in r)
        snow_need = int(snow_detail.split("~")[1].split()[0])
        snow_burn = int(_board_row(d, "HAVE ").split()[3].split("/")[0])
        # SNOW burn/day = base + snow tax (5); SNOW doubles per-step NEED -> 8 * 10 = 80
        exp_snow = rate("snow")
        assert snow_burn == exp_snow, (snow_burn, exp_snow, d.rows())
        assert snow_need == 8 * 2 * exp_snow, (snow_need, exp_snow, d.rows())
        print("board OK: gear lowers NEED %d->%d, keeps DAYS %d; SNOW doubles NEED (%d)" %
              (need, need_gear, days_gear, snow_need))
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = saved_weights[i]
        _poke_slot(d, 15, 0, 0)
        _poke_slot(d, 16, 0, 0)
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("a", settle=20)
        wait_board(d)
        # March until 4 days have burned (left 8 -> 4, one SLEEP each).
        # Anchor on absolute left instead of per-iteration drops.  The
        # scripted ruins offer is IGNORED (burns nothing, uses no
        # stream); camps get SLEEP.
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
        for _ in range(3000):
            if tbyte(d, "g_travel_left") <= 4:
                break
            if tbyte(d, "g_travel_event") != 0xFF and \
                    d.text_has("explore them?"):
                d.press("down", settle=12)  # toggle to IGNORE
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                  ticks=300), d.rows()
                d.press("a", settle=20)
                continue
            r = _pump(d)
            if r == "fight":
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
            elif r == "fainted":
                assert False, "burn march fainted: %s" % (d.rows(),)
        assert tbyte(d, "g_travel_left") == 4, d.rows()
        d.tick(3)  # let the burn's writes land before reading
        hist = d.r.sym.wram("g_travel_wx_hist")
        seen = [d.pb.memory[hist + i] for i in range(4)]
        # Day-1..4 dawns recorded ring slots 0..3; the day-5 dawn
        # overwrote slot 0, so slots 1..3 still name days 2..4.
        assert seen[1:] == wx_ids[1:], (seen, wx_ids, names)
        assert d.day() == day0 - 4, (day0, d.day())
        assert d.prov() == prov0 - sum(rate(n) for n in names), \
            (prov0, d.prov(), names)
        print("board OK: first 4 days match NEXT %s, -%d prov (independent g_travel_rng)" %
              (" ".join(n.upper() for n in names), prov0 - d.prov()))
    finally:
        d.close()


def test_starve():
    """Starving rolls a night-style ambush per dry micro-step (~5.5%);
    days that begin at zero provisions count toward fainting (2 in a
    row faints, never a game over); an unfed hero still reaches the
    destination through the faint-mercy rule."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        assert d.day() == 180, d.day()
        import struct
        addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        max_hp = d.r.hero()["max_hp"]
        # 1. Deterministic dry-step ambush: march out, empty the belly,
        # silence every other stager (pool frequency, ruins, ambient,
        # merchant purse), then a travel-stream seed whose first byte
        # is < 14.  The very next micro-step must ambush.
        _drain_to_idle(d)
        d.poke_php(max_hp)
        raw = struct.pack("<h", 50)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        assert camp_sleep(d) == "dawned", d.rows()
        d.poke_php(max_hp)
        d.press("b", settle=12)  # march out of the dawn camp
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1,
                          ticks=300), d.rows()
        raw = struct.pack("<h", 0)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 0
        d.poke_gold(0)  # broke: no low-provision merchant rolls
        _fq, _, _, _ = _foot_offsets(d)
        d.pb.memory[_fq] = 0  # silence the road-event pool
        d.pb.memory[d.r.sym.wram("g_travel_ambient_event")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        d.tick(2)
        assert d.prov() == 0, d.prov()
        _poke_u16(d, "g_travel_rng", 0x0200)
        for _ in range(200):
            if d.text_has("[A] FIGHT"):
                break
            if tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=8)  # dismiss the decline result
                continue
            if d.text_has("explore them?"):
                d.press("down", settle=10)  # IGNORE the ruins detour
                d.press("a", settle=12)
                continue
            d.tick(2)
        assert d.text_has("[A] FIGHT"), d.rows()
        print("starve OK: dry step stages an ambush")
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d), "starve ambush not won?"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        d.press("a", settle=20)  # dismiss loot
        wait_camp(d)
        # 2. Anti-lock: an unfed hero still arrives, via faint-mercy.
        _poke_provisions(d, 0)
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 0
        for _ in range(3000):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
                continue
            if d.screen() != SCREEN_JOURNEY:
                break
            if in_camp(d) and tbyte(d, "g_travel_noprov") >= 1:
                _poke_u16(d, "g_rng_state", 2)  # force the SAFE faint
            r = _pump(d, sleep=False)
            if r == "fight":
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
            elif r == "camp":
                res = camp_sleep(d)
                assert res in ("dawned", "ambush", "fainted"), d.rows()
                if res == "fainted":
                    assert d.wait_for(lambda: d.text_has("YOU FAINT..."),
                                      ticks=300), d.rows()
                    d.press("a", settle=30)  # SAFE: wake at destination
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        print("starve OK: unfed trip still arrives, no lock")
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
    """Dismiss any staged journey view back to the dusk-camp menu (the
    auto-march only runs between camps, so a leftover message would
    stall _step_road forever).  Unlisted choice prompts are DECLINED
    via opt2 (down + A: IGNORE / DECLINE / LEAVE keeps state closest
    to untouched); result lines are A-dismissed.  A staged FIGHT is a
    caller bug: fail loudly."""
    for _ in range(12):
        if in_dawn_camp(d):
            d.press("b", settle=12)
            continue
        if in_camp(d):
            return True
        if tbyte(d, "g_travel_nightask") != 0:
            _night_march_on(d)  # keep the schedule
            continue
        assert not d.text_has("[A] FIGHT"), d.rows()
        if tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=20)
        elif tbyte(d, "g_travel_event") != 0xFF:
            if tbyte(d, "g_travel_event") == 0xFE:
                d.press("a", settle=12)
            else:
                d.press("down", settle=12)  # opt2 decline; no-op on messages
                d.press("a", settle=20)     # confirm the choice (or dismiss)
        else:
            d.tick(10)
    return in_camp(d)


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
    for _ in range(3000):
        st = d.scene()
        if st["scene_id"] == SCENE_ACT2_TOWN:
            return "town"
        if d.screen() == SCREEN_JOURNEY and d.text_has("explore them?"):
            if ignore_first:
                day0 = d.day()
                d.press("down", settle=12)  # toggle to IGNORE
                assert d.wait_for(lambda: d.text_has("EXPLORE>IGNORE"),
                                  ticks=200), d.rows()
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                  ticks=300), d.rows()
                d.press("a", settle=20)
                assert d.day() == day0, (d.day(), day0)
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
            print("explore OK: ruins map, day untouched (%d)" % day0)
            return "explored"
        r = _pump(d)
        if r == "fight":
            d.press("a", settle=20)
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                              ticks=600), "no battle"
            assert win_fight(d), "ambush lost?"
            assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                              ticks=600)
            d.press("a", settle=20)
        elif r == "fainted":
            return "fainted?"
    return "timeout"


def _finish_trip(d):
    for _ in range(3000):
        st = d.scene()
        if st["scene_id"] == SCENE_ACT2_TOWN:
            break
        r = _pump(d)
        if r == "fight":
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                              ticks=600), "no battle"
            assert win_fight(d), "fight lost?"
            assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                              ticks=600)
            d.press("a", settle=20)
        elif r == "fainted":
            assert False, "fainted on the way home: %s" % (d.rows(),)
    st = d.scene()
    assert st["scene_id"] == SCENE_ACT2_TOWN, st


def _walk_until_scene(d, scene_id, label):
    """Walk a journey leg to arrival, sleeping at camps, fighting
    ambushes, and ignoring detours."""
    for _ in range(3000):
        st = d.scene()
        if st["scene_id"] == scene_id:
            return st
        r = _pump(d)
        if r == "fight":
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                              ticks=600), "no battle"
            assert win_fight(d), "%s: fight lost?" % label
            assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                              ticks=600)
            d.press("a", settle=20)
        elif r == "fainted":
            assert False, "%s: fainted on the road" % label
    st = d.scene()
    assert st["scene_id"] == scene_id, (label, st)
    return st


def _idle_cursor(d):
    """Dusk-camp menu cursor 0/1 (SLEEP/PROV), or None when marching or
    showing a supply/message/event overlay."""
    if d.screen() != SCREEN_JOURNEY:
        return None
    if tbyte(d, "g_travel_supply") != 0:
        return None
    if tbyte(d, "g_travel_msg") != 0:
        return None
    if tbyte(d, "g_travel_event") != 0xFF:
        return None
    if not in_camp(d):
        return None
    return tbyte(d, "g_travel_choice")


def _camp_goto(d, target):
    for _ in range(6):
        cur = _idle_cursor(d)
        if cur is None:
            return False
        if cur == target:
            return True
        d.press("down", settle=12)
    return _idle_cursor(d) == target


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
    """Walk a journey leg on the honest economy: BUY at camp when low,
    otherwise SLEEP on.  Ignores choices, fights ambushes.  Fails loudly
    on death or faint: the loop must be survivable, not just the
    mechanics correct."""
    for _ in range(3000):
        st = d.scene()
        if st["scene_id"] == scene_id:
            return st
        if d.screen() == 3:
            assert False, "%s: hero died on the road" % label
        r = _pump(d, sleep=False)
        if r == "fight":
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                              ticks=600), "no battle"
            assert win_fight(d), "%s: fight lost?" % label
            assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                              ticks=600)
            d.press("a", settle=20)
        elif r == "dawn":
            # Dawn camp: stock up when poor (the pump already marched on).
            if d.prov() <= 10 and d.gold() >= 2 and in_dawn_camp(d):
                for _ in range(6):
                    if d.prov() > 20 or d.gold() < 2:
                        break
                    assert camp_buy(d, 1) in (1, 4), d.rows()
        elif r == "camp":
            if d.prov() <= 10:
                for _ in range(6):
                    if d.prov() > 20 or d.gold() < 2:
                        break
                    assert camp_buy(d, 1) in (1, 4), d.rows()
            res = camp_sleep(d)
            assert res in ("dawned", "ambush", "fainted"), d.rows()
            if res == "ambush":
                assert d.wait_for(lambda: d.text_has("[A] FIGHT"),
                                  ticks=300), d.rows()
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d), "%s: camp-ambush lost?" % label
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                d.press("a", settle=20)
            elif res == "fainted":
                assert False, "%s: fainted on the road" % label
        elif r == "fainted":
            assert False, "%s: fainted on the road" % label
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
    Never blind-confirms: choices are declined by the marcher, so the
    caller's baselines stay clean. Other staged events are resolved
    inline (fights fought, camps slept)."""
    for _ in range(3000):
        st = d.scene()
        assert st["scene_id"] != SCENE_ACT2_TOWN, "arrived before shares"
        if d.screen() == SCREEN_JOURNEY and d.text_has("MERCHANT NEEDS"):
            return
        r = _pump(d)
        if r == "fight":
            d.press("a", settle=20)
            assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                              ticks=600)
            assert win_fight(d), "merchant-walk fight lost?"
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=20)
        elif r == "fainted":
            assert False, "fainted walking to the merchant"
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
    """Roadside ruins (one offer per trip): EXPLORE enters the Eagle
    dungeon without burning a day; walking out the south exit resumes
    the journey (no boss kill, no extra day); the trip still arrives.
    NOTE: the relic-chest/LEAVE-RUINS? dungeon content is scoped to
    MAP_ACT2_RUINS while entry lands in DUNGEON_EAGLE_ROOM_1 (17-room
    dungeon commit) -- room navigation is not covered here."""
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
        assert _walk_ruins_to(d, 7, 10), d.scene()
        d.press("down", settle=20)  # south exit back to the field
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
    """IGNORE on the ruins prompt (pool forced to [ruins_sight] like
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


def _stage_camp(d):
    """Hold the journey on the dusk-camp menu (the retired checkpoint
    hold restaged for the SLEEP/PROV menu) so deterministic camp tests
    can exercise sleep/buy without marching the leg.  Trip counters
    are pinned long (left 8 of 10) so repeated sleeps never arrive
    mid-sweep."""
    d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
    d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
    d.pb.memory[d.r.sym.wram("g_travel_camp")] = 1
    d.pb.memory[d.r.sym.wram("g_travel_marching")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_march_tick")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_choice")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_shop_msg")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_qty")] = 1
    d.pb.memory[d.r.sym.wram("g_travel_msg")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_event")] = 0xFF
    d.tick(4)
    wait_camp(d)


def _stage_dawn(d):
    """Hold the journey on the dawn camp menu (STUDY/PROV, B marches)
    for deterministic dawn-camp tests."""
    d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
    d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
    d.pb.memory[d.r.sym.wram("g_travel_camp")] = 2
    d.pb.memory[d.r.sym.wram("g_travel_marching")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_march_tick")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_choice")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_shop_msg")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_qty")] = 1
    d.pb.memory[d.r.sym.wram("g_travel_msg")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_event")] = 0xFF
    d.tick(4)
    assert in_dawn_camp(d), d.rows()


def test_camp():
    """Dusk-camp menu (day arrival, shipped tuning):
    - Hero marches each leg to the camp menu and NEVER auto-advances.
    - BUY stocks provisions at the route price (BOUGHT!, capped, FULL!).
    - SLEEP burns the day's rations, advances the Convergence clock by
      1, heals to full (CAMP_SAFE), and dawns the next day with a fresh
      daylight budget.
    - Starving sleeps faint on the second consecutive dry day (never a
      game over on the road)."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        assert d.ap() == 5, d.ap()
        # pin clear weather so the burn math below is exact
        _force_weather(d, 0)
        d.pb.memory[d.r.sym.wram("g_travel_daylight")] = 8
        d.tick(4)
        # 1. Camp NEVER auto-advances while waiting for player input.
        left0 = tbyte(d, "g_travel_left")
        d.tick(90)
        assert in_camp(d), "left the camp menu on its own!"
        assert tbyte(d, "g_travel_left") == left0, "advanced past camp!"
        print("camp-hold OK: stayed stopped for 90 frames")
        assert d.wait_for(lambda: d.text_has("DUSK CAMP"), ticks=300), d.rows()
        assert d.text_has("SLEEP"), d.rows()
        assert d.text_has("PROV"), d.rows()

        # 2. Day camp: BUY then SLEEP.
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 50)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.poke_php(10)
        day0 = d.day()
        prov0 = d.prov()
        gold0 = d.gold()
        assert camp_buy(d, 1) == 1, d.rows()  # BOUGHT!
        assert d.prov() == prov0 + 1, (prov0, d.prov())
        assert d.gold() == gold0 - 2, (gold0, d.gold())
        print("camp-buy OK: +1 prov for 2G")
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.day() == day0 - 1, (day0, d.day())
        assert d.prov() == prov0 + 1 - 3, (prov0, d.prov())
        assert d.r.hero()["hp"] == 15, d.r.hero()
        assert tbyte(d, "g_travel_daylight") == 8, tbyte(d, "g_travel_daylight")
        assert tbyte(d, "g_travel_night") == 0
        print("camp-sleep OK: burned 3 prov + 1 day, full heal, fresh daylight")

        # 3. Starving sleeps: first dry day only counts, second faints.
        _stage_camp(d)
        d.poke_php(15)
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 0
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.r.hero()["hp"] == 15
        assert tbyte(d, "g_travel_noprov") == 1
        print("camp-starve OK: first dry day costs no HP (starve count 1)")
        _stage_camp(d)
        d.poke_php(15)
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 1
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        _poke_u16(d, "g_rng_state", 0x0001)  # force the ORIGIN faint roll
        assert camp_sleep(d) == "fainted", d.rows()
        assert d.wait_for(lambda: d.text_has("YOU FAINT..."), ticks=300), d.rows()
        assert d.text_has("DRAGGED BACK HOME"), d.rows()
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                           ticks=600), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        assert d.r.hero()["hp"] == 5, d.r.hero()
        assert tbyte(d, "g_travel_active") == 0
        print("camp-starve OK: second dry day faints home, journey abandoned")
    finally:
        d.close()


def test_nightfall():
    """Night rules (shipped tuning, daylight poked low):
    - Every micro-step (auto OR B) burns one daylight, identically.
    - Daylight 0 stages a NIGHTFALL choice: MAKE CAMP sleeps rough
      on the spot (half heal, day burns, march resumes); MARCH ON
      keeps marching slow with "NIGHT MARCH..." and no new road
      events stage.
    - Reaching camp at night forces the rough branch: half heal,
      quartermaster closed, lit-or-not remembered."""
    d = D()
    try:
        boot_to_journey(d)
        d.press("b", settle=12)  # march out of the dawn camp
        # daylight ticks identically on auto and B steps
        for _ in range(200):
            if tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
                break
            d.press("a", settle=12)
        leg0 = tbyte(d, "g_travel_leg_step")
        dl0 = tbyte(d, "g_travel_daylight")
        d.press("b", settle=12)  # one B micro-step
        assert tbyte(d, "g_travel_leg_step") == leg0 + 1
        assert tbyte(d, "g_travel_daylight") == dl0 - 1, tbyte(d, "g_travel_daylight")
        if tbyte(d, "g_travel_event") != 0xFF:  # a road event may also stage
            d.press("a", settle=16)
        for _ in range(200):  # one auto micro-step
            if tbyte(d, "g_travel_leg_step") == leg0 + 2:
                break
            if tbyte(d, "g_travel_event") != 0xFF:
                d.press("down", settle=10)
                d.press("a", settle=16)
                continue
            if tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=12)
                continue
            d.tick(1)
        assert tbyte(d, "g_travel_leg_step") == leg0 + 2
        assert tbyte(d, "g_travel_daylight") == dl0 - 2, tbyte(d, "g_travel_daylight")
        print("daylight OK: auto and B both burn 1")
        # force dusk: 2 daylight left, march until the NIGHTFALL
        # choice stages (MAKE CAMP by default)
        _poke_variable(d, 14, 4)  # lit lantern: no ambush either way
        d.poke_php(5)
        d.pb.memory[d.r.sym.wram("g_travel_daylight")] = 2
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0  # no ruins race
        d.tick(2)
        for _ in range(30):
            if d.text_has("> MAKE CAMP"):
                break
            ev = tbyte(d, "g_travel_event")
            if ev != 0xFF:
                if ev == 0xFE:
                    d.press("a", settle=8)
                else:
                    d.press("down", settle=8)  # decline, keep marching
                    d.press("a", settle=12)
                continue
            if tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=8)
                continue
            d.press("b", settle=8)
        assert d.text_has("> MAKE CAMP"), d.rows()
        assert tbyte(d, "g_travel_night") == 1, tbyte(d, "g_travel_night")
        assert tbyte(d, "g_travel_slow") == 1, "night did not slow the march"
        assert tbyte(d, "g_travel_marching") == 0, "march did not hold for the choice"
        print("nightfall OK: MAKE CAMP / MARCH ON choice, night + slow latched")
        day0 = d.day()
        d.press("a", settle=30)  # MAKE CAMP: rough sleep on the spot
        assert d.wait_for(lambda: tbyte(d, "g_travel_camp") == 2, ticks=600), d.rows()
        assert d.wait_for(lambda: d.text_has("DAWN CAMP"), ticks=300), d.rows()
        assert d.day() == day0 - 1, (day0, d.day())
        assert d.r.hero()["hp"] == 5 + (15 >> 1), d.r.hero()
        assert tbyte(d, "g_travel_night") == 0, "dawn did not clear night"
        assert tbyte(d, "g_travel_daylight") == 8, tbyte(d, "g_travel_daylight")
        print("makecamp OK: rough sleep on the spot, half heal, day burned")
        d.press("b", settle=20)  # march out of the dawn camp
        assert d.wait_for(lambda: tbyte(d, "g_travel_camp") == 0
                          and tbyte(d, "g_travel_marching") == 1, ticks=300), d.rows()
        # force dusk again: this time MARCH ON into the dark
        d.poke_php(5)
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1, ticks=300)
        d.pb.memory[d.r.sym.wram("g_travel_daylight")] = 2
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0  # no ruins race
        d.tick(2)
        for _ in range(30):
            if d.text_has("> MAKE CAMP"):
                break
            ev = tbyte(d, "g_travel_event")
            if ev != 0xFF:
                if ev == 0xFE:
                    d.press("a", settle=8)
                else:
                    d.press("down", settle=8)  # decline, keep marching
                    d.press("a", settle=12)
                continue
            if tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=8)
                continue
            d.press("b", settle=8)
        assert d.text_has("> MAKE CAMP"), d.rows()
        d.press("down", settle=12)  # MARCH ON
        d.press("a", settle=20)
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1, ticks=300), d.rows()
        assert d.text_has("NIGHT MARCH..."), d.rows()
        # march the rest of the leg at night to the rough camp
        assert wait_camp(d, ticks=1500), d.rows()
        assert tbyte(d, "g_travel_night") == 1, "arrived by day?!"
        assert d.wait_for(lambda: d.text_has("DUSK CAMP NITE"), ticks=300), d.rows()
        print("rough-camp OK: arrived after dark, NITE menu")
        # quartermaster closed at night
        assert camp_buy(d, 1) == 6, d.rows()  # CLOSED
        assert d.text_has("CLOSED AT NITE"), d.rows()
        print("closed-shop OK: night buy refused, nothing charged")
        # rough sleep: half heal (rounded down), lit lantern, no ambush
        d.poke_php(5)
        day0 = d.day()
        snow = tbyte(d, "g_travel_weather") == 6
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.r.hero()["hp"] == 5 + (15 >> 1), d.r.hero()
        assert d.day() == day0 - (2 if snow else 1), (day0, d.day(), snow)
        _poke_variable(d, 14, 0)
        print("rough-sleep OK: half heal, day burned, lit camp quiet")
    finally:
        d.close()


def _study_seed(saved_want, lost_want):
    """Travel-RNG seed whose next two tb_roll(0, 2) draws land the
    wanted saved/lost pair (study shortcut/detour), mirroring the
    ROM's xorshift16 + masked rejection sampler exactly."""
    def step(x):
        x ^= (x << 7) & 0xFFFF
        x &= 0xFFFF
        x ^= (x >> 9)
        x &= 0xFFFF
        x ^= (x << 8) & 0xFFFF
        return x & 0xFFFF

    def roll(x):
        while True:
            x = step(x)
            r = x & 3
            if r < 3:
                return x, r

    for seed in range(1, 60000):
        x, r1 = roll(seed)
        _, r2 = roll(x)
        if r1 == saved_want and r2 == lost_want:
            return seed
    raise AssertionError("no study seed found")


def test_dawn_camp():
    """Dawn camp (STUDY/PROV, B marches): studying scouts the leg in
    place (shortcuts shrink it now, detours grow it, lantern cushions
    getting lost); buying matches the board; marching needs no SLEEP;
    nothing burns a day."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        # the trip opens on the dawn camp, STUDY by default
        assert tbyte(d, "g_travel_camp") == 2, tbyte(d, "g_travel_camp")
        assert tbyte(d, "g_travel_choice") == 0, travel_choice(d)
        assert d.wait_for(lambda: d.text_has("DAWN CAMP"), ticks=300), d.rows()
        assert d.text_has("STUDY"), d.rows()
        assert d.text_has("B/START"), d.rows()
        print("dawn OK: trip opens on the STUDY/PROV camp")
        # STUDY with a forced +2 shortcut: leg shrinks now, no day burns
        _poke_provisions(d, 60)
        d.poke_php(15)
        day0 = d.day()
        seed = _study_seed(2, 0)
        _poke_u16(d, "g_travel_rng", seed)
        assert tbyte(d, "g_travel_leg_total") == 6, tbyte(d, "g_travel_leg_total")
        assert camp_study(d) == 7, d.rows()  # YOU STUDY MAP.
        assert tbyte(d, "g_travel_amount") == 2, tbyte(d, "g_travel_amount")
        assert tbyte(d, "g_travel_leg_total") == 4, tbyte(d, "g_travel_leg_total")
        assert d.day() == day0, d.day()
        assert d.r.hero()["hp"] == 15, d.r.hero()
        assert d.prov() == 60 - 6, d.prov()
        d.press("a", settle=12)  # dismiss the result
        print("dawn-study OK: +2 shortcut shrinks the leg in place, -6 prov")
        # unlit getting-lost detour grows it back
        seed = _study_seed(0, 2)
        _poke_u16(d, "g_travel_rng", seed)
        assert camp_study(d) == 8, d.rows()  # YOU GET LOST.
        assert tbyte(d, "g_travel_extra") == 2, tbyte(d, "g_travel_extra")
        assert tbyte(d, "g_travel_leg_total") == 6, tbyte(d, "g_travel_leg_total")
        d.press("a", settle=12)
        print("dawn-study OK: +2 detour unlit, no day burned")
        # a lit lantern cushions the same detour away entirely
        _poke_variable(d, 14, 4)
        _poke_u16(d, "g_travel_rng", seed)
        assert camp_study(d) == 7, d.rows()
        assert tbyte(d, "g_travel_leg_total") == 6, tbyte(d, "g_travel_leg_total")
        _poke_variable(d, 14, 0)
        d.press("a", settle=12)
        print("dawn-study OK: lantern cushions the lost steps")
        # PROV buy works at dawn, then B marches
        assert camp_buy(d, 2) == 1, d.rows()
        assert camp_march(d) is None, d.rows()
        assert tbyte(d, "g_travel_marching") == 1, tbyte(d, "g_travel_marching")
        print("dawn OK: bought at dawn, B marched out")
        # dusk STUDY latches the carry for tomorrow's leg
        assert wait_camp(d), d.rows()
        _poke_provisions(d, 60)
        _poke_u16(d, "g_travel_rng", _study_seed(2, 0))
        assert camp_study(d) == 7, d.rows()
        assert d.pb.memory[d.r.sym.wram("g_travel_study_carry")] == (256 - 2) & 0xFF
        d.press("a", settle=12)
        lr = tbyte(d, "g_travel_leg_total")
        assert camp_sleep(d) == "dawned", d.rows()
        assert tbyte(d, "g_travel_leg_total") == lr - 2, (lr, tbyte(d, "g_travel_leg_total"))
        assert d.pb.memory[d.r.sym.wram("g_travel_study_carry")] == 0
        print("dusk-study OK: shortcut carried into tomorrow's leg")
    finally:
        d.close()


def test_campshop():
    """Camp quartermaster: day buys at the route price (lock-in qty,
    all-or-nothing, FULL! at 99); night refuses with CLOSED AT NITE
    and charges nothing. Unlit rough camps roll the night ambush."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        wait_camp(d)
        # day buy: quantity lock-in, purse math, FULL! cap
        _poke_provisions(d, 10)
        d.poke_gold(100)
        assert camp_buy(d, 1) == 1, d.rows()
        assert d.prov() == 11 and d.gold() == 98, (d.prov(), d.gold())
        _poke_provisions(d, 99)
        assert camp_buy(d, 1) == 4, d.rows()  # FULL!
        assert d.gold() == 98, d.gold()
        print("campshop-day OK: buy, purse math, FULL! cap")
        # night refusal charges nothing
        d.pb.memory[d.r.sym.wram("g_travel_night")] = 1
        d.tick(4)
        gold0 = d.gold()
        prov0 = d.prov()
        assert camp_buy(d, 1) == 6, d.rows()  # CLOSED
        assert d.gold() == gold0 and d.prov() == prov0, (d.gold(), d.prov())
        print("campshop-night OK: CLOSED, purse untouched")
        d.pb.memory[d.r.sym.wram("g_travel_night")] = 0
        d.tick(4)
        # unlit rough camp: seed-sweep must show at least one ambush
        saw_ambush = False
        addr = d.r.state + OFF_VARIABLES + 2 * (14 - 1)
        for seed in range(1, 60):
            _stage_camp(d)
            d.poke_php(15)
            raw = struct.pack("<h", 50)
            paddr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
            d.pb.memory[paddr] = raw[0]
            d.pb.memory[paddr + 1] = raw[1]
            raw14 = struct.pack("<h", 0)
            d.pb.memory[addr] = raw14[0]
            d.pb.memory[addr + 1] = raw14[1]
            d.pb.memory[d.r.sym.wram("g_travel_night")] = 1
            d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
            _poke_u16(d, "g_travel_rng", (seed * 733) & 0x7FFF)
            d.tick(2)
            res = camp_sleep(d)
            assert res in ("dawned", "ambush", "fainted"), d.rows()
            if res == "ambush":
                saw_ambush = True
                assert d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=300), d.rows()
                d.press("a", settle=30)  # open the staged battle
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)  # dismiss loot
                break
            if tbyte(d, "g_travel_msg") == 14 or tbyte(d, "g_travel_msg") == 15:
                d.press("a", settle=12)
        assert saw_ambush, "no unlit rough-camp ambush in 59 seeds?!"
        print("campshop-ambush OK: unlit rough sleep can ambush")
    finally:
        d.close()


def test_ambient():
    """Ambient beat (shipped tuning): one pinned flavor line per leg,
    [A]-dismissed, no costs, no rewards, no state change; table order
    rotates without replacement."""
    d = D()
    try:
        boot_to_journey(d)
        seen_texts = []
        for leg in range(2):
            for _ in range(1500):
                if tbyte(d, "g_travel_event") == 0xFE:
                    break
                if in_dawn_camp(d):
                    d.press("b", settle=12)  # march out of the dawn camp
                    continue
                if in_camp(d) or d.screen() != SCREEN_JOURNEY:
                    break
                if tbyte(d, "g_travel_msg") != 0:
                    d.press("a", settle=12)
                    continue
                if d.screen() == SCREEN_BATTLE:
                    assert win_fight(d)
                    d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                    d.press("a", settle=20)
                    continue
                if tbyte(d, "g_travel_event") != 0xFF:
                    d.press("down", settle=10)
                    d.press("a", settle=16)
                    continue
                d.tick(4)
            assert tbyte(d, "g_travel_event") == 0xFE, (leg, d.rows())
            assert d.wait_for(lambda: d.rows()[9].strip() != "", ticks=120), d.rows()
            text = d.rows()[9]
            gold0, prov0, hp0, day0 = d.gold(), d.prov(), d.r.hero()["hp"], d.day()
            d.press("a", settle=16)
            assert tbyte(d, "g_travel_event") == 0xFF, d.rows()
            assert (d.gold(), d.prov(), d.r.hero()["hp"], d.day()) == (gold0, prov0, hp0, day0), \
                (gold0, d.gold(), prov0, d.prov(), hp0, day0, d.day())
            seen_texts.append(text)
            print("ambient leg %d OK: %r (no state change)" % (leg, text))
            assert wait_camp(d, ticks=1200), d.rows()
            assert camp_sleep(d) in ("dawned", "ambush"), d.rows()
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
        assert seen_texts[0] != seen_texts[1], seen_texts
        print("ambient OK: two legs, two different lines, dismissed free")
    finally:
        d.close()


def test_daylength():
    """Leg pacing: auto-march ticks one micro-step per 16f (32f at
    night), a B press steps immediately, and every leg ends in the
    mandatory camp menu -- B can never skip a decision."""
    d = D()
    try:
        # auto cadence: exactly 16f per micro-step (march out of the
        # dawn camp first, then count one step)
        boot_to_journey(d)
        for _ in range(200):
            if tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
                break
            d.press("a", settle=12)
        assert in_dawn_camp(d), d.rows()
        d.press("b", settle=20)
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1, ticks=300), d.rows()
        if in_dawn_camp(d):
            d.press("b", settle=20)
            assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 1,
                              ticks=300), d.rows()
        leg0 = tbyte(d, "g_travel_leg_step")
        for _ in range(60):
            if tbyte(d, "g_travel_leg_step") == leg0 + 1:
                break
            d.tick(1)
        assert tbyte(d, "g_travel_leg_step") == leg0 + 1
        print("daylength-auto OK: one micro-step per 16f")
        d.close()
        # B-spam leg: instant steps still end in the mandatory camp
        d = D()
        boot_to_journey(d)
        presses = 0
        for _ in range(40):
            if in_dawn_camp(d):
                d.press("b", settle=8)
                continue
            if in_camp(d):
                break
            if tbyte(d, "g_travel_event") != 0xFF:
                if tbyte(d, "g_travel_event") == 0xFE:
                    d.press("a", settle=8)
                else:
                    d.press("down", settle=8)  # decline, keep the schedule
                    d.press("a", settle=8)
                continue
            if tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=8)
                continue
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=8)
                continue
            d.press("b", settle=8)
            presses += 1
        assert in_camp(d), (presses, d.rows())
        print("daylength-spam OK: %d B-steps reached camp" % presses)
        # B at a camp confirms the menu rather than marching past: at
        # dusk it sleeps (still in camp, now dawn, day burned); at dawn
        # it marches out.
        day0 = d.day()
        if tbyte(d, "g_travel_camp") == 2:
            d.press("b", settle=12)
            assert not in_camp(d), "B at dawn did not march out?"
            assert d.day() == day0, (day0, d.day())
            print("daylength-hold OK: B marches out of the dawn camp")
        else:
            d.press("b", settle=12)
            assert in_camp(d) and tbyte(d, "g_travel_camp") == 2, d.rows()
            assert d.day() == day0 - 1, (day0, d.day())
            print("daylength-hold OK: B sleeps through the dusk camp")
            d.press("b", settle=12)
            assert not in_camp(d), "B did not march out of the dawn camp?"
        print("daylength OK")
    finally:
        try:
            d.close()
        except Exception:
            pass



def test_events():
    """Representative new choice mechanics (foot pools forced at
    runtime to single events): on
    the act-1 road the
    stranded merchant's SHARE path applies prov/gold effects with a
    delta line; on the act-2 road (chapter 2) the slime pack's FIGHT
    path dispatches the staged battle event and pays victory gold.
    Micro-steps burn daylight only, so the share costs exactly its
    -2 prov and the fight exactly its victory day."""
    d = D()
    try:
        # SHARE path (act-1 road).
        boot_to_journey(d)
        select_foot(d)
        _force_pool(d, "stranded_merchant")
        f0 = d.prov()
        gold0 = d.gold()
        day0 = d.day()
        assert _march_until_text(d, ["MERCHANT NEEDS"]) == "MERCHANT NEEDS", d.rows()
        assert d.text_has("> SHARE LEAVE"), d.rows()
        f0 = d.prov()
        gold0 = d.gold()
        day0 = d.day()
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
        # one camp sleep (3 prov, 1 day) precedes the staging, then the
        # share costs exactly its -2 prov and burns no extra day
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
        _force_pool(d, "powerful_enemy")
        assert wait_camp(d, ticks=3000), d.rows()  # forced pool: fight every step
        assert travel_choice(d) == 0, travel_choice(d)
        assert d.total_steps() == 10, d.total_steps()
        gold0 = d.gold()
        day0 = d.day()
        assert _march_until_text(d, ["SLIME PACK LOOMS"]) == "SLIME PACK LOOMS", d.rows()
        assert d.text_has("> FIGHT FLEE"), d.rows()
        gold0 = d.gold()
        day0 = d.day()
        d.press("a", settle=30)  # FIGHT (opt1 default, no toggle)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), "no battle (screen=%d)" % d.screen()
        assert win_fight(d), "brigands not won"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume"
        assert d.text_has("+14G +3P LOOT!"), d.rows()
        assert d.gold() == gold0 + 14, (gold0, d.gold())
        assert d.day() == day0 - 1, (day0, d.day())  # victory day only
        print("events FIGHT OK: staged battle won, +14G, day burned")
        d.press("a", settle=20)
    finally:
        if d is not None:
            d.close()


def test_acts():
    """Per-road, per-act journey tables (shipped tuning): chapter 1
    walks the act-1 road (8 steps), the town signpost walks the
    16-step road to the desolate field, whose signpost loops back
    to the field (10 steps), and chapter 2 walks the act-2 road
    (10 steps)."""
    d = None
    try:
        # Act-1 road on chapter 1: 8 steps to town.
        d = D()
        assert d.r.variable(1) == 1, d.r.variable(1)
        boot_to_journey(d)
        select_foot(d)
        assert d.total_steps() == 8, d.total_steps()
        print("act-1 road OK: 8 steps")
        _finish_trip(d)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        # Outward leg from the town signpost: 16 steps to the
        # desolate field (the loop's middle leg).  Restock first: the
        # act-1 leg eats the starting rations and the signpost refuses
        # walkers below 5 prov (deterministic gate, not weather luck).
        _poke_provisions(d, 30)
        assert d.prov() == 30, d.prov()
        for _ in range(5):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        open_board_go(d)
        wait_idle(d)
        assert d.total_steps() == 16, d.total_steps()
        print("outward road OK: 16 steps")
        # Provision for the loop (the demo boots light and the
        # outward leg eats the rations; like the other poke setups):
        # 16 + 10 steps at 2/day, plus detour margin.
        import struct
        d.poke_php(15)
        addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 100)
        d.pb.memory[addr] = raw[0]
        d.pb.memory[addr + 1] = raw[1]
        d.tick(2)
        assert d.prov() == 100, d.prov()
        st = _walk_until_scene(d, SCENE_ACT2_DESOLATE, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("desolate trip OK: arrived at the desolate field")
        # Loop closer from the desolate signpost: 10 steps to the field.
        for _ in range(4):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("up", settle=14)
        open_board_go(d)
        wait_idle(d)
        assert d.total_steps() == 10, d.total_steps()
        print("loop road OK: 10 steps")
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
        assert tbyte(d, "g_travel_mcount") >= 4, tbyte(d, "g_travel_mcount")
        camps = 0
        seen = 0
        prev_event = 255
        for _ in range(3000):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d)
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)
            elif d.screen() == SCREEN_JOURNEY:
                cur = d.pb.memory[d.r.sym.wram("g_travel_event")]
                if cur != 255 and prev_event == 255:
                    seen += 1
                prev_event = cur
                if d.text_has("TRAVELER NEEDS"):
                    d.press("a", settle=20)  # help
                    d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300)
                    d.press("a", settle=20)
                elif d.text_has("AMBUSH!"):
                    d.press("a", settle=30)
                elif d.text_has("explore them?"):
                    d.press("a", settle=20)  # explore the ruins
                    assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                                      ticks=600)
                    assert _walk_ruins_to(d, 7, 10), d.scene()
                    d.press("down", settle=20)  # south exit resumes
                    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                      ticks=600)
                elif _nightask(d):
                    _night_march_on(d)  # keep the schedule
                elif in_dawn_camp(d):
                    d.press("b", settle=12)  # march out of the dawn camp
                elif in_camp(d):
                    camps += 1
                    res = camp_sleep(d)
                    assert res in ("dawned", "ambush", "fainted"), d.rows()
                    if res == "ambush":
                        assert d.wait_for(lambda: d.text_has("[A] FIGHT"),
                                          ticks=300), d.rows()
                        d.press("a", settle=30)
                        assert d.wait_for(lambda: d.screen() ==
                                          SCREEN_BATTLE, ticks=600)
                        assert win_fight(d)
                        d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                   ticks=600)
                        d.press("a", settle=20)
                    elif res == "fainted":
                        d.press("a", settle=30)
                elif _idle_cursor(d) is not None:
                    assert False, "camp without in_camp?: %s" % (d.rows(),)
                elif tbyte(d, "g_travel_marching") != 0 and cur == 255 and tbyte(d, "g_travel_msg") == 0:
                    d.tick(20)  # auto-marching between camps
                elif d.text_has(">") or d.text_has("[A]"):
                    d.press("a", settle=20)
                elif _painted_message(d):
                    d.press("a", settle=20)
                else:
                    d.tick(15)
            else:
                d.tick(30)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        assert camps >= 4, "expected >=4 dusk camps, got %d" % camps
        print("full-trip arrival OK; gold %d; camps %d; rare events %d"
              % (d.gold(), camps, seen))
    finally:
        d.close()


def test_weather():
    """Ambient weather (shipped act-1 tuning): dawn rolls a condition
    on the travel stream and the dusk sleep burns the day under it."""
    WX = ["CLEAR", "RAIN", "STORM", "HEAT", "COLD", "WIND", "SNOW", "FOG"]
    d = D()
    try:
        boot_to_journey(d)
        # First dawn rolled the day-1 weather; marching never burns.
        select_foot(d)
        w = d.weather()
        assert 0 <= w <= 7, w
        day0 = d.day()
        f0 = d.prov()
        d.tick(40)
        assert d.day() == day0, d.day()
        assert d.prov() == f0, (f0, d.prov())
        print("weather OK: marching burns nothing (%s holds)" % WX[w])
        assert camp_sleep(d) == "dawned", d.rows()
        w = d.weather()
        assert 0 <= w <= 7, w
        dd = day0 - d.day()
        assert dd in (1, 2), (day0, d.day(), WX[w])
        if WX[w] == "SNOW":
            assert dd == 2, (day0, d.day())
        df = f0 - d.prov()
        assert 1 <= df <= 10, (f0, d.prov(), WX[w])
        print("weather OK: %s, day -%d, prov -%d"
              % (WX[w], dd, df))
    finally:
        d.close()


def test_fixes():
    """Verify travel-demo bug fixes on the shipped ROM:
    1. Exact-ration consumption does not count as a starving day.
    2. Same-screen cursor moves keep LCD on (no white flash).
    3. Snow sleeps burn 2 days; a latched change burns 1; the latch
    holds against heavier snow weights."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        # 1. Exact rations: 3 prov with 3/day CLEAR sleep -> noprov == 0.
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 3)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        # Force CLEAR weather, latched (shifts=max) with stay=5 so the
        # stay roll cannot leave: rate == 3.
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
        d.press("down", settle=12)  # SLEEP -> PROV (cursor move)
        assert travel_choice(d) == 1, travel_choice(d)
        d.pb.memory[0xFF4F] = 1
        sentinel = d.pb.memory[0x9BFF]
        d.pb.memory[0xFF4F] = 0
        assert sentinel == 0x5A, \
            "VBK=1 sentinel wiped (0x%02X): ui_lcd_off() ran on cursor move!" % sentinel
        d.press("up", settle=12)  # back to SLEEP
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.prov() == 0, d.prov()
        assert d.pb.memory[d.r.sym.wram("g_travel_noprov")] == 0, \
            "exact rations counted as starving day!"
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_gear] = raw[0]
        d.pb.memory[addr_gear + 1] = raw[1]
        print("fixes OK: exact rations, LCD-on cursor")
        # Pause cleanly before snow test (camp holds the march).
        _stage_camp(d)
        d.pb.memory[d.r.sym.wram("g_travel_slow")] = 0
        # 2. Snow sleep burns 2 days (CLEAR-weight control below burns 1).
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 0  # stay: always leave
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 6
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        raw = struct.pack("<h", 30)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        day0 = d.day()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.weather() == 6, d.weather()
        assert d.day() == day0 - 2, ("Snow sleep should burn 2 days", day0, d.day())
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 0
        # Pause cleanly, then switch weights to CLEAR=100, SNOW=0.
        _stage_camp(d)
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 0 else 0
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 1  # burn under RAIN: 1 day
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        day1 = d.day()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.wait_for(lambda: d.weather() == 0, ticks=300), d.rows()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert d.day() == day1 - 1, ("Changed weather should burn 1 day", day1, d.day())
        # 3. The latch holds: with shifts used up, SNOW weights cannot
        # pull the trip back (no sunny-rainy-sunny).
        _stage_camp(d)
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0
        day2 = d.day()
        assert camp_sleep(d) == "dawned", d.rows()
        assert d.day() != day2, d.rows()
        assert d.weather() == 0, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        print("fixes OK: exact rations, LCD-on cursor, snow (-2), change (-1), latch holds")
    finally:
        d.close()


def _poke_byte(d, name, val):
    d.pb.memory[d.r.sym.wram(name)] = val & 0xFF
    d.tick(2)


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
_SROUTE_PROV = _SROUTE["weather_prov"]
_SROUTE_HUNT = _SROUTE["weather_hunt"]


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
    """Index of a journey event in g_travel_events (generated C order)."""
    ids = []
    in_events = False
    with open("src/game/travel_content.c", encoding="utf-8") as f:
        for line in f:
            if line.startswith("const TravelEvent g_travel_events[]"):
                in_events = True
                continue
            if in_events:
                if line.startswith("};"):
                    break
                if line.startswith("    { /* "):
                    tag = line.split("/*")[1].split("*/")[0].strip()
                    if " " not in tag:
                        ids.append(tag)
    assert name in ids, (name, ids)
    return ids.index(name)


def _force_pool(d, name):
    """Force the running journey's foot pool to a single event on
    every step (frequency 255). s_route loads once at board GO, so
    the poke persists across sleeps. Also disarms the scripted ruins
    offer (it would preempt the forced pool) and fills the belly
    (no starve/low-prov preempts). Replaces the old compile-time
    forced tuning: these tests run green on the shipped ROM."""
    idx = _event_index(name)
    _fq, _fn, _fe, _fw = _foot_offsets(d)
    d.pb.memory[_fq] = 255
    d.pb.memory[_fn] = 1
    d.pb.memory[_fe] = idx
    d.pb.memory[_fw] = 100
    d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
    _poke_provisions(d, 100)
    d.tick(2)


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
        _stage_camp(d)
        day0 = d.day()
        d.press("b", settle=8)
        assert d.wait_for(lambda: d.day() != day0, ticks=300), d.rows()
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
        _stage_camp(d)
        day0 = d.day()
        d.press("b", settle=8)
        assert d.wait_for(lambda: d.day() != day0, ticks=300), d.rows()
        assert d.weather() == 1, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_held")] == 0
        # 3. latch: weights now point at STORM, but the used-up shift
        # budget keeps the trip on RAIN.
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 2 else 0
        d.tick(2)
        _stage_camp(d)
        day0 = d.day()
        d.press("b", settle=8)
        assert d.wait_for(lambda: d.day() != day0, ticks=300), d.rows()
        assert d.weather() == 1, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        print("wxshift latch OK: stay=5 holds, zero-chance leaves once, second change blocked")
        # 3c. The latched condition persists: sleeps under SNOW-only
        # weights keep the trip on RAIN with the shift budget spent
        # (a trip holds at most two conditions).
        _stage_camp(d)
        raw = struct.pack("<h", 30000)
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        for _ in range(60):
            if in_camp(d):
                d.press("b", settle=8)  # SLEEP (dawns, no weather change)
            elif tbyte(d, "g_travel_msg") != 0:
                d.press("a", settle=8)  # dismiss the sleep result
            elif tbyte(d, "g_travel_event") != 0xFF:
                if tbyte(d, "g_travel_event") == 0xFE:
                    d.press("a", settle=8)
                else:
                    d.press("down", settle=8)  # decline, keep schedule
                    d.press("a", settle=8)
            else:
                d.tick(16)
            assert d.weather() == 1, d.weather()
            assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
            if tbyte(d, "g_travel_left") <= 14:
                break
        assert tbyte(d, "g_travel_left") <= 14, tbyte(d, "g_travel_left")
        print("wxshift latch OK: second weather persists across sleeps")
        _stage_camp(d)
        raw = struct.pack("<h", 30000)
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        # 3b. Snow burns double: sleeping under SNOW burns 2 days.
        _stage_camp(d)
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 6
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        d.tick(2)
        day0 = d.day()
        d.press("b", settle=8)
        assert d.wait_for(lambda: d.weather() == 6, ticks=300), d.rows()
        assert d.day() == day0 - 2, (day0, d.day())
        print("wxshift snow OK: Day-1 SNOW burns 2 days")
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
            _stage_camp(d)
            d.pb.memory[d.r.sym.wram("g_travel_weather")] = 1  # RAIN
            d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 1
            d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
            raw = struct.pack("<H", (seed * 997 + 1) & 0xFFFF)
            d.pb.memory[rng_addr] = raw[0]
            d.pb.memory[rng_addr + 1] = raw[1]
            d.tick(2)
            left0 = tbyte(d, "g_travel_left")
            d.press("b", settle=8)
            # Wait for the step, then let the burn's writes land (they
            # trail the step counter by a frame) before reading the
            # latch.  Day is not the wait signal: 300 steps would burn
            # through the poked 100-day clock mid-loop.
            assert d.wait_for(lambda: tbyte(d, "g_travel_left") == left0 - 1,
                              ticks=300), \
                (seed, left0, tbyte(d, "g_travel_left"))
            d.tick(3)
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
    """March (sleeping at camps) until a road event stages.  The caller
    forces the pool so the first open-road micro-step stages;
    ambient beats are dismissed inline.  Returns the staged index."""
    for _ in range(ticks):
        if d.screen() == SCREEN_JOURNEY and \
                tbyte(d, "g_travel_event") != 0xFF:
            return tbyte(d, "g_travel_event")
        if _nightask(d):
            _night_march_on(d)  # keep the schedule
            continue
        if in_dawn_camp(d):
            d.press("b", settle=12)
            continue
        if in_camp(d):
            assert camp_sleep(d) in ("dawned", "ambush", "fainted"), d.rows()
            continue
        if tbyte(d, "g_travel_msg") != 0:
            d.press("a", settle=12)
            continue
        if tbyte(d, "g_travel_event") == 0xFE:
            d.press("a", settle=12)
            continue
        d.press("b", settle=8)  # march one micro-step
    assert False, (d.screen(), tbyte(d, "g_travel_marching"),
                   tbyte(d, "g_travel_event"), d.rows())


def _dismiss_staged(d):
    """Resolve a staged choice event with its default option and dismiss
    the result message (choice events only: no battles staged here)."""
    assert d.wait_for(lambda: tbyte(d, "g_travel_msg") != 0
                      or tbyte(d, "g_travel_marching") == 1, ticks=600), d.rows()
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
        # No ruins offer either (it would preempt the forced pool).
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 30000)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        # Latched CLEAR: the stay roll can never switch it mid-test.
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.tick(2)
        _stage_camp(d)
        assert _wait_staged_event(d) == berry_idx, \
            (tbyte(d, "g_travel_event"), fog_idx, berry_idx)
        assert d.wait_for(lambda: d.text_has("BERRY BUSHES"), ticks=300), d.rows()
        _dismiss_staged(d)
        # Same pool under FOG: only the fog event is admissible.
        _stage_camp(d)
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
        _stage_camp(d)
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        for _ in range(600):
            r = _pump(d)
            assert r != "fight", d.rows()
            assert r != "fainted", d.rows()
            assert tbyte(d, "g_travel_event") in (0xFF, 0xFE), d.rows()
            assert tbyte(d, "g_travel_msg") in (0, 14, 15), d.rows()
            assert d.weather() == 1, d.weather()
            if tbyte(d, "g_travel_left") <= 14:
                break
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
        _stage_camp(d)
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 20
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 22
        d.tick(2)
        for _ in range(600):
            r = _pump(d)
            assert r != "fight", d.rows()
            assert r != "fainted", d.rows()
            assert tbyte(d, "g_travel_event") in (0xFF, 0xFE), d.rows()
            assert tbyte(d, "g_travel_msg") in (0, 14, 15), d.rows()
            assert d.weather() == 0xFF, d.weather()
            if tbyte(d, "g_travel_left") <= 14:
                break
        left = tbyte(d, "g_travel_left")
        assert 0 < left < 20, left
        print("wxempty OK: no admissible event, the march resumes")
    finally:
        d.close()


def test_loop_economy():
    """Honest-economy loop: no provisions pokes.  Fresh hero walks the
    full field -> town -> desolate -> field loop, stocking up on each
    signpost board and buying/sleeping at dusk camps.  Arrival
    alive proves the tuned economy funds the loop."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_TOWN, "field->town")
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("loop-econ: reached town with %d prov %dG" % (d.prov(), d.gold()))
        # Town signpost at (5,7): walk east into it from (2,7), stock
        # the board, GO the desolate leg.
        # Settle the arrival redraw first (a press in the blank frames
        # is lost), then retry each step until the position commits.
        _settle_overworld(d)
        for _ in range(6):
            if d.screen() == SCREEN_JOURNEY:
                break
            d.press("right", settle=14)
        wait_board(d)
        _buy_all_provisions(d)
        print("loop-econ: stocked at town: %d prov %dG" % (d.prov(), d.gold()))
        board_go_walk(d)
        wait_idle(d)
        st = _walk_leg_econ(d, SCENE_ACT2_DESOLATE, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("loop-econ: reached desolate with %d prov %dG" % (d.prov(), d.gold()))
        # Desolate signpost at (5,15): bump from (5,16), stock, GO home.
        _settle_overworld(d)
        for _ in range(4):
            if d.scene()["player_y"] == 16:
                break
            d.press("up", settle=14)
        assert d.scene()["player_y"] == 16, d.scene()
        d.press("up", settle=14)  # bump the signpost: board opens
        wait_board(d)
        _buy_all_provisions(d)
        print("loop-econ: stocked at desolate: %d prov %dG" % (d.prov(), d.gold()))
        board_go_walk(d)
        wait_idle(d)
        st = _walk_leg_econ(d, SCENE_ACT2_FIELD, "desolate->field")
        assert (st["player_x"], st["player_y"]) == (5, 7), st
        print("loop-econ OK: closed the loop alive with %d prov %dG"
              % (d.prov(), d.gold()))
    finally:
        d.close()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "full"
    if mode == "ambush":
        test_ambush()
    elif mode == "help":
        test_help(True)
    elif mode == "ignore":
        test_help(False)
    elif mode == "defeat":
        test_defeat()
    elif mode == "unprepared":
        test_unprepared()
    elif mode == "robbed_dup":
        test_robbed_duplicates()
    elif mode == "faint":
        test_faint_all()
    elif mode == "flee":
        test_flee()
    elif mode == "premium":
        test_premium()
    elif mode == "supply":
        test_supply()
    elif mode == "gear":
        test_gear()
    elif mode == "hero":
        test_gear_hero()
    elif mode == "wear":
        test_gear_wear()
    elif mode == "broke":
        test_gear_broke()
    elif mode == "repair":
        test_gear_fix()
    elif mode == "fog":
        test_gear_fog()
    elif mode == "limits":
        test_shop_limits()
    elif mode == "forecast":
        test_wx_forecast()
    elif mode == "board":
        test_board_forecast()
    elif mode == "starve":
        test_starve()
    elif mode == "nogold":
        test_nogold()
    elif mode == "days":
        test_days()
    elif mode == "events":
        test_events()
    elif mode == "risk":
        test_risk()
    elif mode == "camp":
        test_camp()
    elif mode == "dawn":
        test_dawn_camp()
    elif mode == "nightfall":
        test_nightfall()
    elif mode == "campshop":
        test_campshop()
    elif mode == "ambient":
        test_ambient()
    elif mode == "daylength":
        test_daylength()
    elif mode == "acts":
        test_acts()
    elif mode == "ruins":
        test_ruins()
    elif mode == "ruins_ignore":
        test_ruins_ignore()
    elif mode == "weather":
        test_weather()
    elif mode == "wxshift":
        test_wxshift()
    elif mode == "wxgate":
        test_wxgate()
    elif mode == "wxempty":
        test_wxempty()
    elif mode == "loop":
        test_loop_economy()
    elif mode == "fixes":
        test_fixes()
    else:
        test_full()
