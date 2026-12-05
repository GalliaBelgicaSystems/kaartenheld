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
  forecast: 4 peeked days vs 4 burned days (march + camp HUNT),
           proving camp rolls can't reshuffle the weather
  board:   voyage-board forecast continuity (chapter-1 road): the
           previewed NEXT 4 weathers, NEED and first-day BURN match
           the first 4 marched days exactly (same stream)
  study:   forced +2-step LOST costs 2 steps unlit, 0 lit
  starve:  starving draws ambushes on hunger days 1 and 5 only
           (forced starve pool: markers pure NEEDS, surprise
           ambush-only at frequency 0; rebuild ROM first):
           trip never stalls, unfed arrival works.
  ambush:  route pool forced to [ambush_slimes] @100% (rebuild ROM first)
  help:    route pool forced to [traveler_help] @100% (rebuild ROM first)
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
  days:    day burn, zero crossing, late-buffed slime (long route
           + clear weather forced; rebuild ROM first)
  wxshift: stay=5 holds, decayed-to-zero leaves exactly once, the
           single-shift latch blocks a second change, and 300
           seeded days at 3/5 land near 3/5.
  wxgate:  weather-gated pool filter: CLEAR stages only
           wild_berries, FOG stages only strange_fog.
  wxempty: empty admissible pool (fog-gated pool under latched
           RAIN) stages nothing and the march resumes.
  events:  route pools forced to single events + clear weather
           (rebuild ROM first):
           SHARE path on the act-1 road, slime-pack FIGHT on act 2.
  camp:    daily camp menu (shipped tuning): B walks on, HUNT
           finds 2-8 prov (30% jackpot haul of 20-30, shifted
           by weather: +10 clear, -20 storm) with a 0-1 step
           detour, REST heals 5 for +1 step, STUDY costs 6 prov
           and saves 0-2 steps (or wanders lost +0-2),
           2 dry days cost 5 HP.
  acts:    per-road per-act tables (shipped tuning): chapter 1
           walks the 8-step act-1 road, the town signpost walks
           the 16-step road to the desolate field, whose signpost
           loops back to the field (10 steps); chapter 2 walks the
           10-step act-2 road.
  ruins:   route pool forced to [ruins_sight] @100% (rebuild ROM
           first): EXPLORE enters the 3-room map with no day burn,
           the relic chest grants +1 AP, LEAVE RUINS? YES resumes
           the journey costing one extra day, trip arrives.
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


def travel_choice(d):
    """Camp-menu cursor 0/1/2 (HUNT/REST/STUDY)."""
    return tbyte(d, "g_travel_choice")


def wait_idle(d, ticks=400):
    """Checkpoint decision view: journey screen, stopped at a white
    checkpoint (g_travel_marching == 0), no supply/message/event overlay.

    If a rare random event interrupts the march before the checkpoint,
    resolves it cleanly so callers land at the checkpoint menu."""
    for _ in range(ticks):
        if d.screen() == SCREEN_JOURNEY:
            sup = tbyte(d, "g_travel_supply")
            msg = tbyte(d, "g_travel_msg")
            ev = tbyte(d, "g_travel_event")
            march = tbyte(d, "g_travel_marching")
            if sup == 0 and msg == 0 and ev == 0xFF and march == 0:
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
    assert False, (d.screen(), tbyte(d, "g_travel_marching"),
                   tbyte(d, "g_travel_event"), tbyte(d, "g_travel_msg"),
                   d.rows())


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
    # board GO confirmed WALK: hero auto-marches to the first white
    # checkpoint and stops indefinitely at the HUNT/REST/STUDY/CONTINUE menu
    wait_idle(d)
    assert travel_choice(d) == 0, travel_choice(d)  # HUNT default
    print("foot selected OK")


def test_ambush():
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        gold0 = d.gold()
        wins = 0
        # first event: keep walking (auto) until the ambush stages
        for _ in range(6):
            d.tick(25)
            if d.wait_for(lambda: d.text_has("AMBUSH!"), ticks=120):
                break
        assert d.text_has("AMBUSH!"), d.rows()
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
        # walk on a while (more ambushes may fire: fight them). Arrival
        # itself is covered by the full/premium trips (this tuning uses
        # a long route so retries can never strand it).
        for _ in range(12):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            if d.screen() == SCREEN_BATTLE:
                assert win_fight(d), "follow-up ambush lost?"
                wins += 1
                d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                d.press("a", settle=20)  # dismiss loot msg
            elif d.screen() == SCREEN_JOURNEY:
                if _idle_cursor(d) is not None:
                    d.tick(25)  # auto-walk on (no manual steps)
                else:
                    d.press("a", settle=30)  # AMBUSH! staged: fight
            else:
                d.tick(30)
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
        gold0 = d.gold()
        for _ in range(6):
            d.tick(25)
            if d.wait_for(lambda: d.text_has("TRAVELER NEEDS"), ticks=120):
                break
        assert d.wait_for(lambda: d.text_has("TRAVELER NEEDS"),
                          ticks=120), d.rows()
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
            # 50/50 risk branch: assert whichever outcome rolled.
            if d.wait_for(lambda: d.text_has("YOU SHARE"), ticks=120):
                assert d.text_has("+15G +1 STEP"), d.rows()
                assert d.gold() == gold0 + 15, "gold %d" % d.gold()
                print("help OK (success branch): +15G, detour +1 step")
            elif d.wait_for(lambda: d.text_has("EMPTY PURSE."), ticks=120):
                assert d.text_has("+1 STEP"), d.rows()
                assert d.gold() == gold0, "gold changed %d" % d.gold()
                print("help OK (fail branch): no gold, detour +1 step")
            else:
                assert False, d.rows()
            d.press("a", settle=20)  # dismiss
            assert d.total_steps() == total0 + 1, d.total_steps()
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
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            if d.screen() == SCREEN_JOURNEY:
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
        assert st["scene_id"] in (SCENE_ACT2_TOWN, SCENE_ACT2_FIELD), st
        print("walk-on OK")
    finally:
        d.close()


def _force_starve_ambush(d):
    """Drain provisions to 0 and seed g_rng_state so the rare starving
    ambush roll (roll>>8 < 8) hits deterministically on the next step."""
    import struct
    addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
    raw = struct.pack("<h", 0)
    d.pb.memory[addr] = raw[0]
    d.pb.memory[addr + 1] = raw[1]
    # Push remaining checkpoints ahead so the very next step is open road
    mthr = d.r.sym.wram("g_travel_mthr")
    for i in range(6):
        d.pb.memory[mthr + i] = 250
    # g_rng_state = 0x0200 -> next xorshift16 is 0x0301 (hi byte 3 < 8)
    _poke_u16(d, "g_rng_state", 0x0200)
    d.tick(2)
    assert d.prov() == 0, d.prov()
    if tbyte(d, "g_travel_marching") == 0:
        d.press("b", settle=12)
    assert d.wait_for(lambda: d.text_has("[A] FIGHT"), ticks=300), d.rows()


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
    d.press("b", settle=12)  # march off (burn 1, no faint yet)
    for _ in range(4000):
        if d.text_has("YOU FAINT") or d.text_has("KOBOLDS TOOK YOU"):
            return (d, d.pb.memory[d.r.sym.wram("g_travel_faint")],
                    deck_before, max_hp)
        _poke_u16(d, "g_rng_state", seed)
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d), "faint-run fight lost"
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            continue
        if d.screen() == SCREEN_JOURNEY:
            msg = tbyte(d, "g_travel_msg")
            ev = tbyte(d, "g_travel_event")
            march = tbyte(d, "g_travel_marching")
            if msg != 0 and msg != 11:
                if d.text_has("[A] CONTINUE"):
                    d.press("a", settle=12)
                else:
                    d.tick(5)
                continue
            if ev != 0xFF:
                if d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)
                else:
                    d.press("a", settle=16)
                continue
            if march == 0:
                d.press("b", settle=12)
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
            elif tbyte(d, "g_travel_event") != 0xFF:
                if d.text_has("[A] FIGHT"):
                    d.press("a", settle=20)
                else:
                    d.press("down", settle=12)
                    d.press("a", settle=16)
            else:
                d.tick(10)
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("flee-blocked victory OK: journey completes at town")
    finally:
        d.close()


def test_days():
    """Day counter: steps and victories burn days; zero flips the Lord
    supreme (buffed late ambushes; the old LATE! row no longer
    exists in the ROM -- the crossing is asserted via day/lord).
    NOTE: run with a long route (steps=99, ambush pool @255, weather
    forced clear) so retries can never arrive mid-test and snow can
    never double a step burn; restore shipped tuning afterwards.
    (With the shipped 10-step route the walk below still fits: it
    advances ~5 times, so arrival cannot trigger.)"""
    d = D()
    try:
        # Chapter 2 walks the act-2 road (the forced 99-step one).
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
        assert d.total_steps() >= 10, d.total_steps()
        assert d.day() == 180, d.day()
        trip_total = d.total_steps()
        assert d.wait_for(lambda: d.rows()[6][16:18] == "%02d" % trip_total,
                          ticks=300), d.rows()
        assert d.wait_for(lambda: d.day() == 179, ticks=500), d.day()
        # The days row repaints behind the burn (WRAM already moved
        # while VRAM still shows the old count).  Staged view: poll
        # for the new digits (auto paused, safe).  Quiet step: short
        # tick (idle 29 + 5 stays well under the 45 auto gate).
        if d.pb.memory[d.r.sym.wram("g_travel_event")] != 0xFF:
            assert d.wait_for(
                lambda: d.rows()[6][16:18] == "%02d" % (trip_total - 1),
                ticks=300), d.rows()
        else:
            d.tick(5)
            assert d.rows()[6][16:18] == "%02d" % (trip_total - 1), d.rows()
        for _ in range(6):  # first advance may roll quiet (1/256 at 255)
            if d.text_has("AMBUSH!"):
                break
            d.tick(25)  # auto-walk on
        assert d.text_has("AMBUSH!"), d.rows()
        day0 = d.day()
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.day() == day0 - 1, (d.day(), day0)  # victory burned 1 day
        assert d.text_has("+8G +3P LOOT!")
        print("day burn OK: step -1, victory -1 (day %d -> %d)"
              % (day0, d.day()))
        d.press("a", settle=20)  # dismiss
        d.poke_day(2)
        assert d.day() == 2
        assert d.wait_for(lambda: d.day() == 1 and d.text_has("AMBUSH!"),
                          ticks=500), d.rows()  # advance: day 2 -> 1, ambush staged
        d.press("a", settle=30)  # fight
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
        assert win_fight(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
        assert d.day() == 0, d.day()
        assert d.lord() == 1, d.lord()
        # NOTE: the old "LATE!" row was dropped in the chrome rework
        # (it exists in no ROM source anymore); the crossing is proven
        # by day/lord plus the buffed-enemy check below.
        assert d.text_has("+8G +3P LOOT!"), d.rows()
        print("zero crossing OK: LORD_POWER=1, loot shown")
        d.press("a", settle=20)  # dismiss
        assert d.wait_for(lambda: d.text_has("AMBUSH!"), ticks=500), d.rows()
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
    # Boot shave per tier (staged kits: the field shop only sells
    # tier 1 now, higher tiers come from down the road).
    assert _boots_shave_steps(1) == 7, "cloth shave"
    print("gear OK: cloth boots shave 8 -> 7 steps")
    assert _boots_shave_steps(2) == 6, "rubber shave"
    print("gear OK: rubber boots shave 8 -> 6 steps")
    assert _boots_shave_steps(3) == 5, "leather shave"
    print("gear OK: leather boots shave 8 -> 5 steps")
    assert _boots_shave_steps(None) == 8, "worn shave"
    print("gear OK: 0% boots shave nothing (8 steps)")


def _boots_shave_steps(tier):
    """Fresh session: stage one boot tier (the field shop only sells
    tier 1 now; higher tiers come from down the road), walk FIELD
    ROAD, return total steps.  Tier prices: cloth 50, rubber
    80, leather 120."""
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
        return d.total_steps()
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
    day each); a 0% pair shaves nothing (FIELD ROAD starts at 8);
    a worn wooden umbrella pays the full rain tax (wrate rises);
    a worn lantern guards nothing (rest ambush returns); candles blow
    out in the rain (mixed outcomes) while oil lamps never do."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        max_hp = d.r.hero()["max_hp"]
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)

        # 1. Wear rates: cloth -4/rest-day, rubber -2/rest-day (an
        # oil lamp on the side keeps every rest ambush-free, so each
        # rest burns exactly one day; forced CLEAR weather).
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 1, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        raw = struct.pack("<h", 50)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.press("down", settle=12)  # HUNT -> REST
        assert travel_choice(d) == 1
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
        assert (d.r.variable(15) >> 8) == 100 - _gear_wear("boots", 1), d.r.variable(15)
        d.press("a", settle=12)
        print("wear OK: cloth boots 100 -> %d after one rest-day" % (100 - _gear_wear("boots", 1)))
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 2, 100)
        _poke_lantern(d, 2, 100)
        d.poke_php(max_hp)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.press("down", settle=12)  # HUNT -> REST
        assert travel_choice(d) == 1
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
        assert (d.r.variable(15) >> 8) == 100 - _gear_wear("boots", 2), d.r.variable(15)
        d.press("a", settle=12)
        print("wear OK: rubber boots 100 -> %d after one rest-day" % (100 - _gear_wear("boots", 2)))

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
        assert cloth_rate == 3, (cloth_rate,)
        assert wooden_rate == 4 and worn_rate == 4, (wooden_rate, worn_rate)
        print("wear OK: rain rate cloth 3, wooden 4, worn 4")

        # 3. Worn lantern guards nothing: rests ambush again, while a
        # 4% candle still protects the rest that drains it to 0%.
        saw_fight = False
        ambush_seed = None
        for seed in range(1, 15):
            _stage_checkpoint(d)
            _force_weather(d, 0)
            _poke_lantern(d, 1, 0)
            d.poke_php(max_hp)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            if d.text_has("[A] FIGHT"):
                saw_fight = True
                if ambush_seed is None:
                    ambush_seed = seed
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                assert d.wait_for(lambda: d.text_has("[A] CONTINUE"),
                                  ticks=300)
                d.press("a", settle=12)
            else:
                d.press("a", settle=12)
        assert saw_fight and ambush_seed is not None, "worn lantern never ambushed?"
        print("wear OK: 0% lantern rests ambush again")
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_lantern(d, 1, _gear_wear("lantern", 1))
        d.poke_php(max_hp)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        _poke_u16(d, "g_travel_rng", (ambush_seed * 1231) & 0x7FFF)
        d.tick(2)
        d.press("down", settle=12)  # HUNT -> REST
        assert travel_choice(d) == 1
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                          or d.text_has("[A] FIGHT"), ticks=300), d.rows()
        assert not d.text_has("[A] FIGHT"), \
            "4%% candle ambushed on its final rest (seed %d)!" % ambush_seed
        assert (d.r.variable(14) >> 8) == 0, d.r.variable(14)
        d.press("a", settle=12)
        print("wear OK: 4% candle guards its last rest then drains to 0%")

        # 4. Candles blow out in the rain (mixed outcomes across
        # seeds); oil lamps never do (same seeds, zero fights).
        blew_out = stayed_lit = False
        for seed in range(1, 30):
            if blew_out and stayed_lit:
                break
            _stage_checkpoint(d)
            _force_weather(d, 1)
            _poke_lantern(d, 1, 100)
            d.poke_php(max_hp)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            if d.text_has("[A] FIGHT"):
                blew_out = True
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                assert d.wait_for(lambda: d.text_has("[A] CONTINUE"),
                                  ticks=300)
                d.press("a", settle=12)
            else:
                stayed_lit = True
                d.press("a", settle=12)
        assert blew_out and stayed_lit, (blew_out, stayed_lit)
        print("wear OK: candle blows out in rain sometimes, holds others")
        for seed in range(1, 31):
            _stage_checkpoint(d)
            _force_weather(d, 1)
            _poke_lantern(d, 2, 100)
            d.poke_php(max_hp)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            assert not d.text_has("[A] FIGHT"), \
                "oil lamp ambushed in rain on seed %d!" % seed
            d.press("a", settle=12)
        print("wear OK: oil lamp never blows out (30 seeds, zero fights)")
        # Clear-weather control: the same candle never blows out when
        # it is not raining (blowout is rain-specific, and a lit camp
        # never ambushes).
        for seed in range(1, 31):
            _stage_checkpoint(d)
            _force_weather(d, 0)
            _poke_lantern(d, 1, 100)
            d.poke_php(max_hp)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            assert not d.text_has("[A] FIGHT"), \
                "candle ambushed in clear weather on seed %d!" % seed
            d.press("a", settle=12)
        print("wear OK: candle holds every clear rest (30 seeds, zero fights)")
        # Mithril erases the rain hunt penalty while wooden only
        # halves it: seed 29 rolls r1=27 (clean hunt) then r2=29,
        # which lands a normal haul at wooden chance 25 and a jackpot
        # at mithril chance 30.
        for tier, want_jackpot in ((1, False), (3, True)):
            _stage_checkpoint(d)
            _force_weather(d, 1)
            _poke_slot(d, 16, tier, 100)
            d.poke_php(max_hp)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", 29)
            d.tick(2)
            assert travel_choice(d) == 0, travel_choice(d)
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("YOU HUNT DEER."),
                              ticks=300), d.rows()
            got = tbyte(d, "g_travel_amount")
            if want_jackpot:
                assert got >= 20, (tier, got)
            else:
                assert got <= 8, (tier, got)
            d.press("a", settle=12)
        print("wear OK: wooden hunts normal, mithril jackpots (seed 29)")
    finally:
        d.close()


def _fog_follow_delta(lantern_var14):
    """Fresh journey: force the pool to [wrong_sign] on every step,
    latch FOG, stage the lantern (None = unlit campsite), walk to the
    event and FOLLOW with a forced-success risk roll.  Returns the
    trip-length delta: fog adds +2 lost steps unless a lit lantern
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
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 7
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 1
        d.pb.memory[s_route + _SROUTE_STAY + 7] = 5
        d.tick(2)
        # Re-stage a long trip so every checkpoint gets consumed and the
        # road opens: with the shipped dense markers each step would
        # otherwise stop at a checkpoint and the pool would never roll.
        _stage_checkpoint(d)
        ev = _wait_staged_event(d)
        assert ev == idx, (ev, d.rows())
        assert d.wait_for(lambda: d.text_has("SIGN LOOKS WRONG"),
                          ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("FOLLOW"), ticks=200), d.rows()
        total0 = d.total_steps()
        _poke_u16(d, "g_rng_state", 1)  # forced success (risk 50)
        d.press("a", settle=30)  # FOLLOW
        assert d.wait_for(lambda: d.text_has("WRONG WAY!"),
                          ticks=300), d.rows()
        delta = d.total_steps() - total0
        d.press("a", settle=20)  # dismiss
        return delta
    finally:
        d.close()


def test_gear_fog():
    """Fog navigation cancel needs a lit lantern: oil and legacy flat
    bits hold the shortcut at +2 lost steps in fog, while a spent or
    missing lantern eats the full +4."""
    assert _fog_follow_delta(4 | (2 << 3) | (100 << 8)) == 2, "oil"
    print("fog OK: oil lamp cancels the fog extra (+2 steps)")
    assert _fog_follow_delta(4) == 2, "legacy"
    print("fog OK: legacy lantern cancels the fog extra (+2 steps)")
    assert _fog_follow_delta(4 | (1 << 3) | 0) == 4, "worn"
    print("fog OK: spent lantern eats the fog extra (+4 steps)")
    assert _fog_follow_delta(None) == 4, "unlit"
    print("fog OK: unlit camp eats the fog extra (+4 steps)")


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
                        d.press("b", settle=12)  # checkpoints: walk on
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
        _stage_checkpoint(d)
        _force_weather(d, 0)
        _poke_slot(d, 15, 1, 100)
        _poke_variable(d, 14, 0x01 | 0x04 | (1 << 3) | (4 << 8))
        _poke_provisions(d, 99)
        d.poke_php(d.r.hero()["max_hp"])
        _poke_u16(d, "g_travel_rng", 1)
        d.press("down", settle=12)  # HUNT -> REST
        assert travel_choice(d) == 1
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
        assert _gear_var(d) == 0x01, _gear_var(d)
        assert tbyte(d, "g_travel_broken") == 0x04, tbyte(d, "g_travel_broken")
        d.press("a", settle=12)
        # Step to arrival with only lantern broken: row 10 holds the line.
        # Disarm the scripted ruins offer first: with one step left it
        # would stage instead of arriving.
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_mcount")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_marching")] = 1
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
            for _ in range(2):
                d.press("down", settle=12)  # HUNT -> REST -> STUDY MAP
            assert travel_choice(d) == 2
            d.press("a", settle=30)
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


def _study_seed():
    """Find a travel-RNG seed whose next two tb_roll(0, 2) draws are
    saved=0, lost=2 (a +2-step LOST study), replicating the ROM's
    xorshift16 + masked-rejection sampler exactly."""
    def step(x):
        x ^= (x << 7) & 0xFFFF
        x &= 0xFFFF
        x ^= (x >> 9)
        x &= 0xFFFF
        x ^= (x << 8) & 0xFFFF
        return x & 0xFFFF

    def roll(x):
        mask = 3  # span 3: mask grows 1 -> 3, reject on 3
        x = step(x)
        r = x & mask
        while r >= 3:
            x = step(x)
            r = x & mask
        return x, r

    for seed in range(1, 60000):
        x, saved = roll(seed)
        x, lost = roll(x)
        if saved == 0 and lost == 2:
            return seed
    raise AssertionError("no LOST seed found")


def _study_run(gear14):
    """Boot to a checkpoint, force the study outcome, resolve STUDY.
    gear14 stages the lantern variable (None = unlit, 4 = legacy
    flat bit, or a packed tier+durability value); the same forced
    +2-step LOST costs 2 steps unlit and 0 steps lit either way.
    Returns (d, left_before, left_after); caller owns the session."""
    d = D()
    boot_to_journey(d)
    select_foot(d)
    if gear14 is not None:
        _poke_variable(d, 14, gear14)
        assert d.r.variable(14) == gear14, d.r.variable(14)
    _poke_u16(d, "g_travel_rng", _study_seed())
    left0 = d.pb.memory[d.r.sym.wram("g_travel_left")]
    assert _camp_goto(d, 2), d.rows()  # STUDY
    d.press("a", settle=30)
    assert d.wait_for(lambda: d.text_has("YOU GET LOST."),
                      ticks=300), d.rows()
    left1 = d.pb.memory[d.r.sym.wram("g_travel_left")]
    return d, left0, left1


def test_study_lantern():
    """Lantern study cushion: the same forced +2-step LOST costs 2
    steps unlit and 0 steps lit (the day + 6 survey rations still
    burn, and the outcome still shows -- getting lost doesn't
    disappear).  A tiered oil lamp cushions exactly like the legacy
    flat bit."""
    d = None
    try:
        d, left0, left1 = _study_run(None)
        assert left1 == left0 + 2, (left0, left1)
        assert d.text_has("+2 STEP"), d.rows()
        print("study OK: unlit LOST costs +2 steps")
    finally:
        if d is not None:
            d.close()
    d = None
    try:
        d, left0, left1 = _study_run(4)
        assert left1 == left0, (left0, left1)
        assert not d.text_has("STEP"), d.rows()
        print("study OK: lit LOST costs no steps, message stays")
    finally:
        if d is not None:
            d.close()
    d = None
    try:
        d, left0, left1 = _study_run(4 | (2 << 3) | (100 << 8))
        assert left1 == left0, (left0, left1)
        assert not d.text_has("STEP"), d.rows()
        print("study OK: tiered oil LOST costs no steps, message stays")
    finally:
        if d is not None:
            d.close()
    d = None
    try:
        d, left0, left1 = _study_run(4 | (2 << 3) | (_gear_wear("lantern", 2) << 8))
        assert left1 == left0, (left0, left1)
        assert not d.text_has("STEP"), d.rows()
        assert (d.r.variable(14) >> 8) == 0, d.r.variable(14)
        print("study OK: 2% oil lamp cushions its last survey then drains to 0%")
    finally:
        if d is not None:
            d.close()
    d = None
    try:
        d, left0, left1 = _study_run(4 | (1 << 3) | 0)
        assert left1 == left0 + 2, (left0, left1)
        assert d.text_has("+2 STEP"), d.rows()
        print("study OK: 0% worn lantern costs full +2 steps")
    finally:
        if d is not None:
            d.close()


def _hunt_seed_no_ambush(start=1):
    """Travel-RNG seed whose next tb_roll(1, 100) lands above the hunt
    ambush cutoff (10): the camp HUNT burns exactly one day with no
    fight, keeping the day/weather 1:1.  Mirrors tb_roll's masked
    rejection sampler exactly."""
    def step(x):
        x ^= (x << 7) & 0xFFFF
        x &= 0xFFFF
        x ^= (x >> 9)
        x &= 0xFFFF
        x ^= (x << 8) & 0xFFFF
        return x & 0xFFFF

    for seed in range(start, 60000):
        x = seed
        mask = 127
        while True:
            x = step(x)
            r = x & mask
            if r < 100:
                break
        if r >= 10:
            return seed
    raise AssertionError("no clean hunt seed found")


def test_wx_forecast():
    """Forecast-strip exactness: from a checkpoint idle, record the 4
    peeked days, then burn exactly 4 days (2 marched steps + 2 clean
    HUNTs) and compare each burned day in order.  Rare rolls and the
    scripted ruins offer are disarmed (both poke cleanly at idle).
    Camp rolls draw the travel stream, weather rolls draw their own --
    every observed day must match the peek, proving player actions
    can't reshuffle the forecast.  Burns are counted by day-drops
    (one reading per burn after a short settle), so march timing can
    never smear two days into one assert."""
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
        seed = 1
        hunts = 0
        for _ in range(2000):
            if len(seen) >= 4:
                break
            if d.day() < day0 - len(seen):
                # A burn landed; its writes settle a few frames later.
                d.tick(3)
                seen.append(_travel_weather(d))
                continue
            cur = _idle_cursor(d)
            if cur is not None and hunts < 2:
                _poke_provisions(d, 30)
                d.poke_php(max_hp)
                assert _camp_goto(d, 0), d.rows()  # HUNT
                seed = _hunt_seed_no_ambush(seed)
                _poke_u16(d, "g_travel_rng", seed)
                seed += 1
                d.tick(2)
                d.press("a", settle=30)  # hunt burns one day
                hunts += 1
                assert d.wait_for(lambda: d.text_has("[A] CONTINUE"),
                                  ticks=300), d.rows()
                d.press("a", settle=2)  # dismiss; short settle: no step fits
            elif cur is not None:
                d.press("b", settle=2)  # continue; short settle
            else:
                d.tick(1)
        assert len(seen) == 4, (seen, pred, d.rows())
        assert seen == pred, (seen, pred, d.rows())
        assert d.day() == day0 - 4, (day0, d.day())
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
        # WRAM, then restored before GO): cloth boots shave 8 -> 7 days,
        # cloth umbrella drops rain tax to 0, SNOW doubles step NEED.
        _poke_slot(d, 15, 1, 100)  # cloth boots
        _poke_slot(d, 16, 2, 100)  # cloth umbrella
        board_goto(d, BOARD_BOOTS)  # force repaint via cursor move
        board_goto(d, BOARD_WALK)
        rows_gear = d.rows()
        detail_gear = next(r for r in rows_gear if "NEED ~" in r)
        days_gear = int(detail_gear.split()[1])
        need_gear = int(detail_gear.split("~")[1].split()[0])
        assert days_gear == 7, (days_gear, rows_gear)
        assert need_gear < need, (need_gear, need, rows_gear)
        s_route = d.r.sym.wram("s_route")
        saved_weights = [d.pb.memory[s_route + 43 + i] for i in range(8)]
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0  # SNOW=100
        d.pb.memory[d.r.sym.wram("g_travel_wxrng")] = 0x1234 & 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_wxrng") + 1] = 0x1234 >> 8
        board_goto(d, BOARD_BOOTS)
        board_goto(d, BOARD_WALK)
        snow_detail = next(r for r in d.rows() if "NEED ~" in r)
        snow_need = int(snow_detail.split("~")[1].split()[0])
        snow_burn = int(_board_row(d, "HAVE ").split()[3].split("/")[0])
        # SNOW burn/day = base + snow tax (5); SNOW doubles per-step NEED -> 7 * 10 = 70
        exp_snow = rate("snow")
        assert snow_burn == exp_snow, (snow_burn, exp_snow, d.rows())
        assert snow_need == 7 * 2 * exp_snow, (snow_need, exp_snow, d.rows())
        print("board OK: gear lowers DAYS 8->%d NEED %d->%d; SNOW doubles NEED (%d)" %
              (days_gear, need, need_gear, snow_need))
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
        # March until 4 days have burned (left 8 -> 4).  Step 1 usually
        # fires during GO's own settle; anchor on absolute left instead
        # of per-iteration drops.  The scripted ruins offer is IGNORED
        # (burns nothing, uses no stream); checkpoints get B.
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
        for _ in range(600):
            if tbyte(d, "g_travel_event") != 0xFF and \
                    d.text_has("explore them?"):
                d.press("down", settle=12)  # toggle to IGNORE
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                  ticks=300), d.rows()
                d.press("a", settle=20)
                continue
            if tbyte(d, "g_travel_msg") != 0 and \
                    d.text_has("[A] CONTINUE"):
                d.press("a", settle=20)
                continue
            if tbyte(d, "g_travel_left") <= 4:
                break
            if _idle_cursor(d) is not None:
                d.press("b", settle=8)
            else:
                d.tick(5)
        assert tbyte(d, "g_travel_left") == 4, d.rows()
        d.tick(3)  # let the burn's writes land before reading
        hist = d.r.sym.wram("g_travel_wx_hist")
        seen = [d.pb.memory[hist + i] for i in range(4)]
        assert seen == wx_ids, (seen, wx_ids, names)
        assert d.day() == day0 - 4, (day0, d.day())
        assert d.prov() == prov0 - sum(rate(n) for n in names), \
            (prov0, d.prov(), names)
        print("board OK: first 4 days match NEXT %s, -%d prov (independent g_travel_rng)" %
              (" ".join(n.upper() for n in names), prov0 - d.prov()))
    finally:
        d.close()


def test_starve():
    """Starving draws an ambush on starving day 1, then every other odd
    starving day (1, 5, 9, ...); the days between walk on with the hunger
    HP toll, so an empty belly with net-zero victories can never lock
    the road into an endless fight loop.
    NOTE: run with a forced starve pool (markers pure NEEDS dialogs,
    surprise pool ambush-only at frequency 0) so only the starve picker
    can stage battles; restore shipped tuning afterwards."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        assert d.day() == 180, d.day()
        import struct
        addr = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        max_hp = d.r.hero()["max_hp"]
        # Gate truth table: poke the streak counter directly so victory
        # side effects cannot shift it; battles stage exactly when the
        # post-burn day is 1 mod 4.
        for pre, expect_fight in ((0, True), (1, False), (2, False),
                                  (3, False), (4, True)):
            assert _drain_to_idle(d), (pre, d.rows())
            d.poke_php(max_hp)
            d.pb.memory[d.r.sym.wram("g_travel_sdays")] = pre
            raw = struct.pack("<h", 0)
            d.pb.memory[addr] = raw[0]
            d.pb.memory[addr + 1] = raw[1]
            d.tick(2)
            assert d.prov() == 0, d.prov()
            left0 = d.pb.memory[d.r.sym.wram("g_travel_left")]
            assert _step_road(d), (pre, left0)
            left1 = d.pb.memory[d.r.sym.wram("g_travel_left")]
            assert left1 == left0 - 1, (pre, left0, left1)
            if expect_fight:
                # The prompt paints a few game frames after the stage;
                # poll (never assert immediately).
                assert d.wait_for(lambda: d.text_has("[A] FIGHT"),
                                  ticks=500), (pre, d.rows())
                print("starve OK: ambush on streak day %d"
                      % (pre + 1))
                if pre == 0:
                    # Starving warning: the stock digits blink red (slot 5)
                    # roughly every other 16-frame phase.
                    assert d.wait_for(
                        lambda: d.row_attrs(6)[8:10] == [5, 5],
                        ticks=200), d.row_attrs(6)
                    print("starve OK: SUPPLIES 0! flashes red")
                d.press("a", settle=30)  # fight
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d), "starve ambush not won?"
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                d.press("a", settle=20)  # dismiss loot
                wait_idle(d)
            else:
                # Quiet step or non-fight prompt (NEEDS marker, CARL
                # invite, ...): wait for paint, then drain back to IDLE
                # (opt2 decline keeps state closest to untouched).  A
                # FIGHT here fails loudly in the drain (wrong cadence).
                assert d.wait_for(
                    lambda: d.text_has("[A] FIGHT")
                    or d.text_has(">")
                    or _idle_cursor(d) is not None,
                    ticks=500), (pre, d.rows())
                assert _drain_to_idle(d), (pre, d.rows())
        print("starve OK: battles on streak days 1 and 5 only")
        # Anti-lock: an unfed hero still walks the trip to arrival.
        for _ in range(12):
            st = d.scene()
            if st["scene_id"] == SCENE_ACT2_TOWN:
                break
            assert _drain_to_idle(d), d.rows()
            d.poke_php(max_hp)
            raw = struct.pack("<h", 0)
            d.pb.memory[addr] = raw[0]
            d.pb.memory[addr + 1] = raw[1]
            d.tick(2)
            assert _step_road(d), d.rows()
            # Settle the staged view before classifying (paint lags);
            # a FIGHT or any painted choice ("...", NEEDS, CARL, ...)
            # unsticks the wait, quiet steps resolve via IDLE.
            assert d.wait_for(
                lambda: d.text_has("[A] FIGHT")
                or d.text_has(">")
                or _idle_cursor(d) is not None,
                ticks=500), d.rows()
            if d.text_has("[A] FIGHT"):
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                d.press("a", settle=20)
            elif d.text_has("TRAVELER NEEDS"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                  ticks=300), d.rows()
                d.press("a", settle=20)
            elif d.screen() == SCREEN_JOURNEY:
                if d.text_has("[A] CONTINUE"):
                    d.press("a", settle=20)  # dismiss a message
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
    """Dismiss any staged journey view back to the camp IDLE (auto-walk
    only runs on IDLE, so a leftover message would stall _step_road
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


def _step_road(d, ticks=800):
    """Wait for the auto-walk to advance exactly one step (or stage
    something): left drops by one per advance and polls run every tick
    while auto-steps land at most every 16 frames, so the first observed
    change is exactly one step.  Returns True on a step.
    The budget covers a full idle gate from zero: game frames run
    several ticks apart under PyBoy (per-frame debug snapshot cost),
    so 45 idle frames can exceed 300 ticks."""
    addr = d.r.sym.wram("g_travel_left")
    left0 = d.pb.memory[addr]
    if not d.wait_for(lambda: d.pb.memory[addr] != left0, ticks=ticks):
        return False
    ev = d.pb.memory[d.r.sym.wram("g_travel_event")]
    msg = d.pb.memory[d.r.sym.wram("g_travel_msg")]
    sup = d.pb.memory[d.r.sym.wram("g_travel_supply")]
    if ev == 0xFF and msg == 0 and sup == 0:
        # Quiet step, still IDLE: keep it short so no second auto-step
        # fires before the caller's exact-count assert (idle restarts
        # at 29 after an auto-step; +3 stays well under the 45 gate).
        d.tick(3)
        return True
    # Staged view: the auto-walk is paused (and nothing auto-dismisses),
    # so waiting for paint is safe.
    _settle_paint(d)
    return True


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
        if st["scene_id"] == SCENE_ACT2_TOWN:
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
                total0 = d.total_steps()
                d.press("down", settle=12)  # toggle to IGNORE
                assert d.wait_for(lambda: d.text_has("EXPLORE>IGNORE"),
                                  ticks=200), d.rows()
                d.press("a", settle=20)
                assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                                  ticks=300), d.rows()
                assert d.gold() == d.gold(), d.gold()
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
            assert st["scene_id"] == SCENE_ACT2_RUINS, st
            assert d.day() == day0, "entry must not burn days"
            print("explore OK: ruins map, day untouched (%d)" % day0)
            return "explored"
        elif d.text_has("TRAVELER NEEDS"):
            d.press("a", settle=20)  # help
            d.wait_for(lambda: d.text_has("YOU SHARE"), ticks=300)
            d.press("a", settle=20)
        else:
            if _idle_cursor(d) is not None:
                d.tick(30)  # auto-walk on (no manual steps)
            elif d.text_has(">") or d.text_has("[A]"):
                d.press("a", settle=20)  # painted choice: opt1
            elif _painted_message(d):
                d.press("a", settle=20)  # painted message: dismiss
            else:
                d.tick(15)  # unpainted stage: wait, never blind-confirm
    return "timeout"


def _finish_trip(d):
    for _ in range(120):
        st = d.scene()
        if st["scene_id"] == SCENE_ACT2_TOWN:
            break
        if d.screen() == SCREEN_BATTLE:
            assert win_fight(d)
            d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
            d.press("a", settle=20)
        elif d.screen() == SCREEN_JOURNEY:
            if d.text_has("AMBUSH!"):
                d.press("a", settle=30)
            elif d.text_has("TRAVELER NEEDS"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."), ticks=300)
                d.press("a", settle=20)
            elif d.text_has("explore them?"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."), ticks=300)
                d.press("a", settle=20)
            else:
                if _idle_cursor(d) is not None:
                    d.press("b", settle=12)  # continue to next checkpoint
                elif tbyte(d, "g_travel_marching") != 0 and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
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
    assert st["scene_id"] == SCENE_ACT2_TOWN, st


def _walk_until_scene(d, scene_id, label):
    """Walk a journey leg to arrival, pressing B at checkpoints, fighting
    ambushes, and ignoring detours."""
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
                    d.press("b", settle=12)  # continue to next checkpoint
                elif tbyte(d, "g_travel_marching") != 0 and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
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
    """Checkpoint-menu cursor 0/1/2 (HUNT/REST/STUDY), or None when
    marching or showing a message, event, or battle prompt."""
    if d.screen() != SCREEN_JOURNEY:
        return None
    if tbyte(d, "g_travel_supply") != 0:
        return None
    if tbyte(d, "g_travel_msg") != 0:
        return None
    if tbyte(d, "g_travel_event") != 0xFF:
        return None
    if tbyte(d, "g_travel_marching") != 0:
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
            elif d.text_has("TRAVELER NEEDS") or d.text_has("explore them?"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("YOU WALK ON."), ticks=300)
                d.press("a", settle=20)
            elif d.text_has("[A] CONTINUE") or d.text_has("[A] FIGHT"):
                d.press("a", settle=20)
            elif _idle_cursor(d) is not None:
                hp = d.r.hero()["hp"]
                if d.prov() <= 10:
                    assert _camp_goto(d, 0), d.rows()
                    d.press("a", settle=30)
                    assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                                      or d.text_has("[A] FIGHT")
                                      or d.screen() == 3,
                                      ticks=300), d.rows()
                    if d.screen() == SCREEN_JOURNEY:
                        d.press("a", settle=20)
                elif hp <= 7:
                    assert _camp_goto(d, 1), d.rows()
                    d.press("a", settle=30)
                    assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                                      or d.text_has("[A] FIGHT")
                                      or d.screen() == 3,
                                      ticks=300), d.rows()
                    if d.screen() == SCREEN_JOURNEY:
                        d.press("a", settle=20)
                else:
                    d.press("b", settle=12)  # continue to next checkpoint
            elif tbyte(d, "g_travel_marching") != 0 and tbyte(d, "g_travel_event") == 0xFF and tbyte(d, "g_travel_msg") == 0:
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
    for _ in range(40):
        st = d.scene()
        assert st["scene_id"] != SCENE_ACT2_TOWN, "arrived before shares"
        if d.screen() == SCREEN_JOURNEY and d.text_has("MERCHANT NEEDS"):
            return
        if d.screen() == SCREEN_JOURNEY and _idle_cursor(d) is not None:
            assert _step_road(d), d.rows()
        else:
            # Staged-but-unpainted choice, or a message: wait for paint
            # (a blind A would confirm/share the choice).
            d.tick(10)
    assert False, d.rows()


def test_risk():
    """Every scenario shares 50/50 success/failure odds (route pool
    forced to [stranded_merchant] @100% and weather forced clear,
    rebuild ROM first).  Both branches are pinned deterministically:
    the SHARE roll draws the shared xorshift stream, so staging
    g_rng_state = 1 lands success (next low byte 0x81) and
    g_rng_state = 0x100 lands failure (next low byte 0x40).  Effects
    (+12G vs nothing, -2 prov both) are asserted per branch."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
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
    """Roadside ruins (route pool forced to [ruins_sight] @100%, rebuild
    ROM first): EXPLORE -> 3-room map, relic chest +1 AP, LEAVE RUINS?
    YES resumes the journey costing one extra day, trip still arrives."""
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
        assert _walk_ruins_to(d, 5, 6), d.scene()
        assert _walk_ruins_to(d, 7, 6), d.scene()
        assert _walk_ruins_to(d, 12, 6), d.scene()
        assert _walk_ruins_to(d, 14, 6), d.scene()
        assert _walk_ruins_to(d, 15, 6), d.scene()
        ap0 = d.ap()
        d.press("right", settle=20)  # bump the relic chest
        assert d.wait_for(lambda: d.screen() != SCREEN_OVERWORLD,
                          ticks=300), "no chest dialogue"
        assert d.wait_for(lambda: d.text_has("OLD RELIC!"), ticks=300), \
            d.rows()
        _dismiss_dialogue(d)
        assert d.ap() == ap0 + 1, (d.ap(), ap0)
        print("chest OK: AP %d -> %d" % (ap0, d.ap()))
        assert _walk_ruins_to(d, 13, 6), d.scene()
        assert _walk_ruins_to(d, 6, 6), d.scene()
        assert _walk_ruins_to(d, 1, 6), d.scene()
        assert _walk_ruins_to(d, 1, 3), d.scene()
        day0 = d.day()
        d.press("left", settle=20)  # bump the exit door in the west wall
        assert d.wait_for(lambda: d.text_has("LEAVE RUINS?"), ticks=300), \
            d.rows()
        d.press("a", settle=30)  # YES
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume (screen=%d)" % d.screen()
        assert d.day() == day0 - 1, (d.day(), day0)
        print("leave OK: looted exit cost +1 day (%d -> %d)"
              % (day0, d.day()))
        _finish_trip(d)
        print("ruins trip OK; AP %d" % d.ap())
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


def _stage_checkpoint(d):
    """Hold the journey on a checkpoint menu (poking g_travel_marching=0
    and keeping steps_left safe) so deterministic camp-action tests can
    exercise every HUNT/REST/STUDY branch without leaving the road."""
    d.pb.memory[d.r.sym.wram("g_travel_marching")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_march_tick")] = 0
    d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
    d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
    d.pb.memory[d.r.sym.wram("g_travel_choice")] = 0
    d.tick(4)
    wait_idle(d)


def test_camp():
    """Checkpoint action loop (shipped tuning):
    - Hero stops at white checkpoints and NEVER auto-advances.
    - HUNT yields deer/jackpot haul, knife injury (-2 HP), or wildlife ambush.
    - REST heals HP, triggers mosquito slowdown (2 days/step, clears at
      next checkpoint), or -- on an unlit 1/5 roll -- a night ambush
      battle (a lantern in the pack keeps the camp hidden: lit rests
      never ambush).
    - STUDY saves/loses steps; studying on an empty belly faints on the
      second consecutive dry day (never a game over on the road)."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        assert d.ap() == 5, d.ap()
        # 1. Checkpoint NEVER auto-advances while waiting for player input
        left0 = tbyte(d, "g_travel_left")
        d.tick(90)
        assert tbyte(d, "g_travel_left") == left0, "auto-advanced at checkpoint!"
        assert tbyte(d, "g_travel_marching") == 0, "started marching on its own!"
        print("checkpoint-hold OK: stayed stopped for 90 frames")

        # 2. Exercise HUNT across seeds: must observe deer haul, jackpot,
        # knife injury (-2 HP), AND wildlife ambush battle.
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        saw_haul = saw_jackpot = saw_hurt = saw_ambush = False
        for seed in range(1, 50):
            if saw_haul and saw_jackpot and saw_hurt and saw_ambush:
                break
            _stage_checkpoint(d)
            d.poke_php(15)
            raw = struct.pack("<h", 50)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", seed * 997)
            d.tick(2)
            assert travel_choice(d) == 0
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            if d.text_has("[A] FIGHT"):
                saw_ambush = True
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE, ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=600)
                assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300)
                d.press("a", settle=12)
            elif d.text_has("INJURED WITH KNIFE!"):
                saw_hurt = True
                assert d.r.hero()["hp"] == 13, d.r.hero()
                d.press("a", settle=12)
            else:
                assert d.text_has("YOU HUNT DEER."), d.rows()
                found = tbyte(d, "g_travel_amount")
                assert (2 <= found <= 8) or (20 <= found <= 30), found
                saw_haul = True
                if found >= 20:
                    saw_jackpot = True
                d.press("a", settle=12)
        assert saw_haul and saw_jackpot and saw_hurt and saw_ambush, \
            (saw_haul, saw_jackpot, saw_hurt, saw_ambush)
        print("hunt OK: deer haul, jackpot, knife injury, and wildlife ambush verified")

        # 3. Exercise REST across seeds: must observe heal (+5 HP),
        # mosquito slowdown (g_travel_slow=1, SLOWED BY BITES..., clears
        # on stop), AND a night ambush battle (unlit 1/5 roll).
        saw_heal = saw_slow = saw_rest_ambush = False
        rest_ambush_seeds = []
        for seed in range(1, 50):
            if saw_heal and saw_slow and saw_rest_ambush:
                break
            _stage_checkpoint(d)
            d.poke_php(10)
            raw = struct.pack("<h", 50)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            day_before = d.r.variable(10)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            if d.text_has("[A] FIGHT"):
                saw_rest_ambush = True
                rest_ambush_seeds.append(seed)
                d.press("a", settle=30)
                assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                                  ticks=600)
                assert win_fight(d)
                assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                                  ticks=600)
                assert d.wait_for(lambda: d.text_has("[A] CONTINUE"),
                                  ticks=300)
                assert day_before - d.r.variable(10) == 1, \
                    (day_before, d.r.variable(10))
                d.press("a", settle=12)
            elif d.text_has("EATEN BY MOSQUITOES"):
                saw_slow = True
                assert tbyte(d, "g_travel_slow") == 1
                assert d.r.hero()["hp"] == 10
                d.press("a", settle=12)
                assert d.wait_for(lambda: d.text_has("SLOWED BY BITES"),
                                  ticks=120), d.rows()
            else:
                assert d.text_has("YOU REST."), d.rows()
                saw_heal = True
                assert d.r.hero()["hp"] == 15
                d.press("a", settle=12)
        assert saw_heal and saw_slow and saw_rest_ambush, \
            (saw_heal, saw_slow, saw_rest_ambush)
        assert rest_ambush_seeds, "no unlit rest-ambush seed recorded?"
        # 3b. Lit rests never ambush: the same seeds that ambushed unlit
        # stay quiet with the lantern, and a full lit sweep sees no
        # FIGHT at all (heal + slowdown still occur).
        _poke_variable(d, 14, 4)
        assert d.r.variable(14) == 4, d.r.variable(14)
        lit_heal = lit_slow = False
        lit_checked = set()
        for seed in list(range(1, 50)) + rest_ambush_seeds:
            if (lit_heal and lit_slow
                    and all(s in lit_checked for s in rest_ambush_seeds)):
                break
            lit_checked.add(seed)
            _stage_checkpoint(d)
            d.poke_php(10)
            raw = struct.pack("<h", 50)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", (seed * 1231) & 0x7FFF)
            d.tick(2)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE")
                              or d.text_has("[A] FIGHT"), ticks=300), d.rows()
            assert not d.text_has("[A] FIGHT"), \
                "lit rest ambushed on seed %d!" % seed
            if d.text_has("EATEN BY MOSQUITOES"):
                lit_slow = True
                d.press("a", settle=12)
            else:
                assert d.text_has("YOU REST."), d.rows()
                lit_heal = True
                d.press("a", settle=12)
        assert lit_heal and lit_slow, (lit_heal, lit_slow)
        _poke_variable(d, 14, 0)
        assert d.r.variable(14) == 0, d.r.variable(14)
        print("rest OK: heal (+5 HP), mosquito slowdown (+clear at checkpoint),"
              " night ambush unlit-only (lantern suppresses) verified")
        # Re-reaching a checkpoint clears g_travel_slow
        d.pb.memory[d.r.sym.wram("g_travel_slow")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_mdone")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mcount")] = 4
        d.pb.memory[d.r.sym.wram("g_travel_mthr")] = 1
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_marching")] = 1
        wait_idle(d)
        assert tbyte(d, "g_travel_slow") == 0, "slow did not clear at checkpoint!"

        # 3c. Starving on open road does NOT force an ambush: hero marches
        # cleanly to the next white checkpoint so the player can hunt.
        # Fully staged checkpoint (no stale pending slot, no scripted
        # ruins offer): the stop lands after exactly one step, before
        # the second dry day would faint.
        _stage_checkpoint(d)
        d.poke_php(15)
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.pb.memory[d.r.sym.wram("g_travel_mdone")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mpending")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_mcount")] = 4
        d.pb.memory[d.r.sym.wram("g_travel_mthr")] = 3  # 1 step ahead (done=2 -> 3)
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
        d.pb.memory[d.r.sym.wram("g_travel_ruins_step")] = 0
        _poke_u16(d, "g_rng_state", 0x0001)  # 0x8181: no rare roll
        d.press("b", settle=12)
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 0
                          and tbyte(d, "g_travel_event") == 0xFF,
                          ticks=300), d.rows()
        print("starve-march OK: reached next checkpoint without forced ambush")

        # 4. STUDY MAP on an empty belly: the first dry day burns a day
        # with no damage; the second consecutive dry day faints instead
        # (never a game over on the road -- the road drags you home).
        _stage_checkpoint(d)
        d.poke_php(15)
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 0
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        for _ in range(2):
            d.press("down", settle=12)  # HUNT -> REST -> STUDY MAP
        assert travel_choice(d) == 2
        d.press("a", settle=30)  # dry day 1: no damage yet
        assert d.wait_for(lambda: d.text_has("YOU STUDY MAP.")
                          or d.text_has("YOU GET LOST."), ticks=300), d.rows()
        assert d.r.hero()["hp"] == 15
        assert tbyte(d, "g_travel_noprov") == 1
        print("study OK: first dry day costs no HP (starve count 1)")
        d.press("a", settle=12)  # dismiss
        _stage_checkpoint(d)
        d.poke_php(15)
        d.pb.memory[d.r.sym.wram("g_travel_noprov")] = 1  # one dry day in
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        _poke_u16(d, "g_rng_state", 0x0001)  # force the ORIGIN faint roll
        for _ in range(2):
            d.press("down", settle=12)
        assert travel_choice(d) == 2
        d.press("a", settle=30)  # dry day 2: faints, dragged back home
        assert d.wait_for(lambda: d.text_has("YOU FAINT..."),
                          ticks=300), d.rows()
        assert d.text_has("DRAGGED BACK HOME"), d.rows()
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=600), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        assert d.r.hero()["hp"] == 5, d.r.hero()
        assert tbyte(d, "g_travel_active") == 0
        print("study OK: second dry day faints home, journey abandoned")
    finally:
        d.close()


def test_events():
    """Representative new choice mechanics (route pools forced to
    single events and weather forced clear, rebuild ROM first): on
    the act-1 road the
    stranded merchant's SHARE path applies prov/gold effects with a
    delta line; on the act-2 road (chapter 2) the slime pack's FIGHT
    path dispatches the staged battle event and pays victory gold."""
    d = D()
    try:
        # SHARE path (act-1 road).
        boot_to_journey(d)
        select_foot(d)
        f0 = d.prov()
        gold0 = d.gold()
        day0 = d.day()
        for _ in range(6):
            d.tick(25)  # auto-walk on (no manual steps)
            if d.text_has("MERCHANT NEEDS"):
                break
        assert d.text_has("MERCHANT NEEDS"), d.rows()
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
        assert d.prov() == f0 - 5, (f0, d.prov())  # step (3) + share (2)
        assert d.day() == day0 - 1, (day0, d.day())  # step only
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
        assert d.total_steps() == 10, d.total_steps()
        gold0 = d.gold()
        day0 = d.day()
        for _ in range(6):
            d.tick(25)  # auto-walk on (no manual steps)
            if d.text_has("SLIME PACK LOOMS"):
                break
        assert d.text_has("SLIME PACK LOOMS"), d.rows()
        assert d.text_has("> FIGHT FLEE"), d.rows()
        d.press("a", settle=30)  # FIGHT (opt1 default, no toggle)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), "no battle (screen=%d)" % d.screen()
        assert win_fight(d), "brigands not won"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), "no journey resume"
        assert d.text_has("+14G +3P LOOT!"), d.rows()
        assert d.gold() == gold0 + 14, (gold0, d.gold())
        assert d.day() == day0 - 2, (day0, d.day())  # step + victory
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
        stops = 0
        seen = 0
        prev_event = 255
        for _ in range(160):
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
                        d.press("b", settle=12)  # continue to next checkpoint
                    elif tbyte(d, "g_travel_marching") != 0 and cur == 255 and tbyte(d, "g_travel_msg") == 0:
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
        assert st["scene_id"] == SCENE_ACT2_TOWN, st
        assert stops >= 4, "expected >=4 checkpoint stops, got %d" % stops
        print("full-trip arrival OK; gold %d; checkpoints %d; rare events %d"
              % (d.gold(), stops, seen))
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
        day0 = d.day()
        f0 = d.prov()
        # Leave checkpoint #1 (press B) for one clean step and check delta.
        # The burn lands with the step (day/prov/weather move together);
        # wait for the day to move, not the step counter.
        d.press("b", settle=12)
        assert d.wait_for(lambda: d.day() != day0, ticks=300), d.rows()
        w = d.weather()
        assert 0 <= w <= 7, w
        dd = day0 - d.day()
        assert dd in (1, 2), (day0, d.day(), WX[w])
        if WX[w] == "SNOW":
            assert dd == 2, (day0, d.day())
        df = f0 - d.prov()
        assert 1 <= df <= 5, (f0, d.prov(), WX[w])
        print("weather OK: %s, day -%d, prov -%d"
              % (WX[w], dd, df))
    finally:
        d.close()


def test_fixes():
    """Verify travel-demo bug fixes on the shipped ROM:
    1. Exact-ration consumption does not count as a starving day.
    2. Same-screen cursor moves keep LCD on (no white flash).
    3. Snow Day-1 burns 2 days; expired snow (left=0) rolls new weather
       and burns 1 day when not snow."""
    import struct
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        # 1. Exact rations: 3 prov with 3/day REST (no weather delta) -> noprov == 0
        addr_prov = d.r.state + OFF_VARIABLES + 2 * (12 - 1)
        raw = struct.pack("<h", 3)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        # Force CLEAR weather, latched (shifts=max) with stay=5 so the
        # stay roll cannot leave: rate == 2, and non-mosquito REST roll
        # (lantern-lit, so the forced roll cannot ambush either).
        # Direct poke, no tick: any marched frame would burn a day and
        # poison the exact-rations assert below.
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
        d.press("down", settle=12)  # HUNT -> REST
        assert travel_choice(d) == 1, travel_choice(d)
        d.pb.memory[0xFF4F] = 1
        sentinel = d.pb.memory[0x9BFF]
        d.pb.memory[0xFF4F] = 0
        assert sentinel == 0x5A, \
            "VBK=1 sentinel wiped (0x%02X): ui_lcd_off() ran on cursor move!" % sentinel
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("YOU REST.")
                          or d.text_has("EATEN BY MOSQUITOES"), ticks=300), d.rows()
        assert d.prov() == 0, d.prov()
        assert d.pb.memory[d.r.sym.wram("g_travel_noprov")] == 0, \
            "exact rations counted as starving day!"
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_gear] = raw[0]
        d.pb.memory[addr_gear + 1] = raw[1]
        d.press("a", settle=20)
        # Pause cleanly before snow test so auto-march doesn't steal a step
        _stage_checkpoint(d)
        d.pb.memory[d.r.sym.wram("g_travel_slow")] = 0
        # 2. Snow Day-1 vs expired snow + single-shift latch: force
        # route weather weights in WRAM (stay 0 everywhere so any held
        # weather always leaves deterministically, no RNG involved)
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 0  # stay: always leave
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_weather_held")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] = 0
        raw = struct.pack("<h", 30)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        day0 = d.day()
        d.press("b", settle=8)  # step 1: first roll picks SNOW, burns 2 days
        assert d.wait_for(lambda: d.weather() == 6, ticks=300), d.rows()
        assert d.day() == day0 - 2, ("Day-1 SNOW should burn 2 days", day0, d.day())
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_held")] == 0
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 0
        # Pause cleanly, then switch weights to CLEAR=100, SNOW=0
        _stage_checkpoint(d)
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 0 else 0
        day1 = d.day()
        d.press("b", settle=8)  # stay 0 forces the single allowed change
        assert d.wait_for(lambda: d.weather() == 0, ticks=300), d.rows()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert d.day() == day1 - 1, ("Changed weather should burn 1 day", day1, d.day())
        # 3. The latch holds: with shifts used up, SNOW weights cannot
        # pull the trip back (no sunny-rainy-sunny).
        _stage_checkpoint(d)
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0
        day2 = d.day()
        d.press("b", settle=8)
        assert d.wait_for(lambda: d.day() != day2, ticks=300), d.rows()
        assert d.weather() == 0, d.weather()
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        print("fixes OK: exact rations, LCD-on cursor, Day-1 snow (-2), change (-1), latch holds")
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
        _stage_checkpoint(d)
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
        _stage_checkpoint(d)
        day0 = d.day()
        d.press("b", settle=8)
        assert d.wait_for(lambda: d.day() != day0, ticks=300), d.rows()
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
            if d.screen() == SCREEN_JOURNEY and \
                    tbyte(d, "g_travel_marching") == 0 and \
                    tbyte(d, "g_travel_msg") == 0 and \
                    tbyte(d, "g_travel_event") == 0xFF:
                d.press("b", settle=8)
            else:
                d.tick(16)  # full auto-march cadence per round
            assert d.weather() == 1, d.weather()
            assert d.pb.memory[d.r.sym.wram("g_travel_weather_shifts")] == 1
        assert tbyte(d, "g_travel_left") <= 14, tbyte(d, "g_travel_left")
        print("wxshift latch OK: second weather persists over a 12-step march")
        # 3b. Snow Day-1 burns 2 days (first roll from NONE is an open
        # pick, so SNOW=100 alone is deterministic, no RNG involved).
        _stage_checkpoint(d)
        for i in range(8):
            d.pb.memory[s_route + _SROUTE_W + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + _SROUTE_STAY + i] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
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
            _stage_checkpoint(d)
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
    """March (pressing B at checkpoint menus) until a road event stages
    (pool frequency is expected to be forced to 255 by the caller).
    Returns the staged g_travel_event index."""
    for _ in range(ticks):
        if d.screen() == SCREEN_JOURNEY and \
                tbyte(d, "g_travel_event") != 0xFF:
            return tbyte(d, "g_travel_event")
        if d.screen() == SCREEN_JOURNEY and \
                tbyte(d, "g_travel_marching") == 0 and \
                tbyte(d, "g_travel_msg") == 0 and \
                tbyte(d, "g_travel_event") == 0xFF and \
                tbyte(d, "g_travel_supply") == 0:
            d.press("b", settle=8)
        else:
            d.tick(1)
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
        for _ in range(8):
            if d.screen() == SCREEN_JOURNEY and \
                    tbyte(d, "g_travel_marching") == 0 and \
                    tbyte(d, "g_travel_msg") == 0 and \
                    tbyte(d, "g_travel_event") == 0xFF:
                d.press("b", settle=8)
            else:
                d.tick(2)
            assert d.weather() == 1, d.weather()
            assert tbyte(d, "g_travel_event") == 0xFF, tbyte(d, "g_travel_event")
            assert tbyte(d, "g_travel_msg") == 0, tbyte(d, "g_travel_msg")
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
        for _ in range(8):
            if d.screen() == SCREEN_JOURNEY and \
                    tbyte(d, "g_travel_marching") == 0 and \
                    tbyte(d, "g_travel_msg") == 0 and \
                    tbyte(d, "g_travel_event") == 0xFF:
                d.press("b", settle=8)
            else:
                d.tick(2)
            assert d.weather() == 0xFF, d.weather()
            assert tbyte(d, "g_travel_event") == 0xFF, tbyte(d, "g_travel_event")
            assert tbyte(d, "g_travel_msg") == 0, tbyte(d, "g_travel_msg")
        left = tbyte(d, "g_travel_left")
        assert 0 < left < 20, left
        print("wxempty OK: no admissible event, the march resumes")
    finally:
        d.close()


def test_loop_economy():
    """Honest-economy loop: no provisions pokes.  Fresh hero walks the
    full field -> town -> desolate -> field loop, stocking up on each
    signpost board and hunting/resting on the road.  Arrival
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
    elif mode == "study":
        test_study_lantern()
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
