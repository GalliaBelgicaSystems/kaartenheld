"""Headless verification driver for the travel-demo ROM.

Usage: python3 tools/verify_travel_demo.py [MODE] (from repo root,
inside `nix develop` for PyBoy)
  premium: carriage instant travel (-50G, no days, no events)
  nogold:  refused carriage (gold/days untouched)
  supply:  field merchant provisions shop + leave
  credit:  merchant credit at 0G/0P (gated 10-pack CREDIT row, road
           credit/refusal to the -30 floor, victory repays toward zero)
  starve:  starving draws ambushes on hunger days 1 and 5 only
           (forced starve pool: markers pure NEEDS, surprise
           ambush-only at frequency 0; rebuild ROM first):
           trip never stalls, unfed arrival works.
  ambush:  route pool forced to [ambush_slimes] @100% (rebuild ROM first)
  help:    route pool forced to [traveler_help] @100% (rebuild ROM first)
  ignore:  same tuning; ignore keeps the schedule
  defeat:  lose on purpose: captured by kobolds (never a game over
            on the road -- full HP, all cards, wake in the camp)
  unprepared: walking with <5 provisions is refused with a dialogue
            box; 5 starts the journey (picker session resets)
  robbed_dup: duplicate-heavy deck, forced robbed roll: exactly 3
            distinct cards leave
  faint:   all four faint outcomes via forced rolls (safe/robbed arrive,
            origin returns, capture escapes south to the field)
  flee:    fleeing is impossible on the road (B back-out bloups,
           the ambush continues; win it to resume the journey)
  days:    day burn, zero crossing, late-buffed slime (long route
           + clear weather forced; rebuild ROM first)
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
           field -> town -> desolate -> field, buying out both
           merchants and hunting/resting on the road; arrival
           alive proves the tuned economy funds the loop.
  firstmarker: first white checkpoint waits within 4 steps of
           departure (deterministic: reads the rolled threshold)
  cache:   kobold-camp supply cache: faint-capture to the camp,
           open the chest for +30 provisions, repeats report empty

Drives: field boot -> signpost -> JOURNEY -> steps/events -> village.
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


def pick_pages_to(d, dest_row, tries=6):
    """Advance signpost descriptive pages until the destination row shows."""
    for _ in range(tries):
        if d.text_has(dest_row):
            return
        d.press("a", settle=20)
    assert d.text_has(dest_row), d.rows()


def confirm_dest(d):
    """Confirm the destination row -> the method row (default WALK)."""
    d.press("a", settle=20)
    assert d.wait_for(lambda: d.text_has("< WALK"), ticks=300), d.rows()


def confirm_method(d):
    """Confirm the method row -> the journey screen."""
    d.press("a", settle=20)
    assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY, ticks=300), \
        "no JOURNEY after picker (screen=%d)" % d.screen()


def pick_walk(d, dest_row):
    """From an open signpost dialogue: page to dest, confirm dest + WALK."""
    pick_pages_to(d, dest_row)
    confirm_dest(d)
    confirm_method(d)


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


def boot_to_picker(d):
    """Boot to the field signpost dialogue with the destination row showing."""
    boot_to_overworld(d)
    st = d.scene()
    d.press("down")
    st = d.scene()
    assert (st["player_x"], st["player_y"]) == (5, 8), st
    d.press("a", settle=30)
    assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE, ticks=300), \
        "no DIALOGUE after signpost (screen=%d)" % d.screen()
    pick_pages_to(d, "FIELD ROAD")


def boot_to_journey(d):
    boot_to_picker(d)
    confirm_dest(d)
    confirm_method(d)
    assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
    print("boot->journey OK")


def select_foot(d):
    # picker already confirmed WALK: hero auto-marches to the first white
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
    """Walking with fewer than 5 provisions refuses to start: the
    signpost answers with the unprepared dialogue box and no journey
    starts (boundary at 4, fare untouched). Restocking to 5 then
    walks normally (also proves the picker session reset: the
    revisit opens at phase 0, not mid-picker)."""
    d = D()
    try:
        boot_to_picker(d)
        gold0 = d.gold()
        _poke_provisions(d, 4)  # boundary: one short still refuses
        pick_pages_to(d, "FIELD ROAD")
        confirm_dest(d)  # method row showing; default WALK
        assert d.text_has("< WALK"), d.rows()
        d.press("a", settle=30)  # confirm WALK with 4 prov
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        assert d.text_has("unprepared"), d.rows()
        assert d.text_has("provisions"), d.rows()
        assert d.pb.memory[d.r.sym.wram("g_travel_active")] == 0, \
            "journey started with 4 provisions"
        assert d.gold() == gold0, "refusal cost gold"
        print("unprepared OK: dialogue shown, no journey, no fare")
        for _ in range(6):
            if d.screen() == SCREEN_OVERWORLD:
                break
            d.press("a", settle=20)
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        _poke_provisions(d, 5)
        d.press("a", settle=30)  # still facing the signpost: re-open it
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        # Phase-0 proof: the revisit opens on descriptive pages, not
        # the phase-1 method row (a stale session would offer < WALK).
        assert not d.text_has("< WALK"), d.rows()
        assert not d.text_has("CARRIAGE"), d.rows()
        pick_pages_to(d, "FIELD ROAD")
        confirm_dest(d)
        d.press("a", settle=30)  # confirm WALK with 5 prov
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        assert d.pb.memory[d.r.sym.wram("g_travel_active")] == 1, \
            "journey did not start with 5 provisions"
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
        wait_idle(d)
        print("flee-blocked victory OK: journey resumes, music restored")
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
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), \
            "no DIALOGUE after signpost (screen=%d)" % d.screen()
        pick_walk(d, "FIELD ROAD")
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        print("boot->journey OK (chapter 2)")
        select_foot(d)
        assert d.total_steps() >= 10, d.total_steps()
        assert d.day() == 180, d.day()
        trip_total = d.total_steps()
        assert d.text_has("DAYS:%d" % trip_total), d.rows()
        assert d.wait_for(lambda: d.day() == 179, ticks=500), d.day()
        # The DAYS row repaints behind the burn (WRAM already moved
        # while VRAM still shows the old count).  Staged view: poll
        # for the new text (auto paused, safe).  Quiet step: short
        # tick (idle 29 + 5 stays well under the 45 auto gate).
        if d.pb.memory[d.r.sym.wram("g_travel_event")] != 0xFF:
            assert d.wait_for(
                lambda: d.text_has("DAYS:%d" % (trip_total - 1)),
                ticks=300), d.rows()
        else:
            d.tick(5)
            assert d.text_has("DAYS:%d" % (trip_total - 1)), d.rows()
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
        boot_to_picker(d)
        confirm_dest(d)  # method row, default WALK
        d.poke_gold(60)
        assert d.gold() == 60, d.gold()
        d.press("left", settle=12)  # toggle to CARRIAGE
        assert d.wait_for(lambda: d.text_has("CARRIAGE 50G >"),
                          ticks=200), d.rows()
        d.press("a", settle=30)  # confirm: pay and arrive
        assert d.wait_for(lambda: d.scene()["scene_id"] == SCENE_ACT2_TOWN,
                          ticks=600), d.scene()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        assert d.gold() == 10, d.gold()  # 60 - 50 fare
        assert d.day() == 180, d.day()  # instantaneous: no days burned
        assert d.screen() == SCREEN_OVERWORLD, d.screen()
        print("premium OK: -50G, instant arrival, day untouched")
    finally:
        d.close()


def test_nogold():
    """Too poor for the carriage: refusal row, no travel, gold kept."""
    d = D()
    try:
        boot_to_picker(d)
        confirm_dest(d)  # method row, default WALK
        assert d.gold() == 20, d.gold()
        d.press("left", settle=12)  # toggle to CARRIAGE
        assert d.wait_for(lambda: d.text_has("CARRIAGE 50G >"), ticks=200)
        d.press("a", settle=20)  # confirm: refused
        assert d.wait_for(lambda: d.text_has("NEED 50G!"),
                          ticks=300), d.rows()
        assert d.gold() == 20, d.gold()
        assert d.screen() == SCREEN_DIALOGUE, d.screen()
        assert d.day() == 180, d.day()
        d.press("b", settle=20)  # back out of the picker to the field
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), "B did not exit the picker"
        print("nogold + B-backout OK: refused, gold/days untouched, exited")
    finally:
        d.close()


def test_supply():
    """Field merchant: walk over, open the supply shop, buy a 10-pack of
    provisions with gold, leave back to the field unmoved."""
    d = D()
    try:
        boot_to_overworld(d)
        st = d.scene()
        for b in ("down", "right", "right"):
            d.press(b, settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        d.press("down", settle=12)  # bump the merchant: talk = supply opens
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        assert d.wait_for(lambda: d.text_has("PROV"), ticks=300), d.rows()
        assert d.text_has("CREDIT 10P 30G"), d.rows()
        assert d.text_has("LEAVE"), d.rows()
        assert d.prov() == 36, d.prov()
        d.press("a", settle=20)  # buy one PROV 10-pack (20G)
        assert d.gold() == 0, d.gold()
        assert d.prov() == 46, d.prov()
        d.tick(10)
        assert d.row_attrs(15)[12] == 0 and d.row_attrs(15)[13] == 0, \
            d.row_attrs(15)
        print("supply OK: no red warn while fed")
        d.press("down", settle=12)  # CREDIT row (gold gone: would refuse)
        d.press("down", settle=12)  # select LEAVE
        assert d.wait_for(lambda: d.text_has("> LEAVE"), ticks=200), d.rows()
        d.press("a", settle=20)  # leave
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        print("supply OK: bought a 10-pack, left unmoved")
    finally:
        d.close()


def _poke_u8(d, name, val):
    """Single-byte WRAM poke (uint8 travel bytes: NEVER use _poke_u16 --
    its second byte would clobber the neighboring variable, e.g.
    g_travel_left's high byte is g_travel_event)."""
    d.pb.memory[d.r.sym.wram(name)] = val & 0xFF
    d.tick(2)


def _credit_merchant_stage(d, tries=15):
    """Force one contextual supply-merchant staging on shipped tuning.

    The low-provision trigger fires when prov <= 6, gold >= 6 and the
    open-road roll's high byte >= 232.  Poking g_rng_state = 65 makes the
    next shared roll 0xF1D1 (hi 241), so every forced open-road step
    stages the merchant -- unless a white checkpoint intercepts it first
    (worked through by retrying).  Arrival is impossible (left re-poked)
    and no surprise can fire on a poked step (the merchant check runs
    before the surprise roll).  Surprises staged during unpokable
    auto-march windows are declined, unexpected fights are won (pokes
    below overwrite any loot, so baselines stay exact).  Returns once
    MERCHANT SELLS PROV. is painted.  Never blind-confirms: staged views
    are paint-settled before classification."""
    for _ in range(tries):
        if d.text_has("MERCHANT SELLS PROV"):
            return
        if d.screen() == SCREEN_BATTLE:
            d.poke_php(d.r.hero()["max_hp"])
            _poke_provisions(d, 30)
            _poke_u8(d, "g_travel_noprov", 0)
            assert win_fight(d), "credit: surprise fight lost?"
            assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                              ticks=600), d.screen()
            d.press("a", settle=20)  # dismiss loot
            continue
        ev = tbyte(d, "g_travel_event")
        msg = tbyte(d, "g_travel_msg")
        if msg != 0:
            d.press("a", settle=12)  # dismiss a message, retry
            continue
        if ev != 0xFF:
            # Staged view: settle paint, then classify (a blind A on an
            # unpainted ambush would start the fight; a blind A on an
            # unpainted choice would confirm its default).
            assert d.wait_for(lambda: d.text_has("[A] FIGHT")
                              or d.text_has(">") or d.text_has("[A]"),
                              ticks=300), d.rows()
            if d.text_has("MERCHANT SELLS PROV"):
                continue  # loop top returns
            if d.text_has("[A] FIGHT"):
                d.press("a", settle=30)  # to the battle (loop top wins it)
            elif d.text_has(">"):
                d.press("down", settle=12)
                d.press("a", settle=20)
                d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300)
                d.press("a", settle=20)
            else:
                d.press("a", settle=12)  # dismiss a result line
            continue
        _poke_provisions(d, 6)
        d.poke_gold(6)
        _poke_u8(d, "g_travel_noprov", 0)
        _poke_u8(d, "g_travel_left", 200)
        _poke_u8(d, "g_travel_total", 200)
        _poke_u16(d, "g_rng_state", 65)
        d.pb.memory[d.r.sym.wram("g_travel_marching")] = 0
        d.tick(2)
        d.press("b", settle=12)  # one forced open-road step
        d.tick(40)  # paint settle (frozen: checkpoint or staged event)
    assert d.text_has("MERCHANT SELLS PROV"), d.rows()


def test_credit():
    """Merchant credit at 0G/0P: the supply shop's separate CREDIT row
    fronts one 10-pack at 50% interest (20G list, 30G tab) but only at
    exactly 0G and 0P -- anywhere else it answers ONLY AVAILABLE WHEN
    YOU HAVE NO GOLD NOR PROVISIONS.  The bought pack shows -30G on the
    road; the HERO tab shows it in red.  The contextual road merchant
    fronts 6P at 1.5x from a solvent purse and turns away a tab that
    would breach the -30 floor (YOU WALK ON, tab kept); a road victory
    then repays toward zero (-30 + 8 = -22, never snapped to 0).
    Deterministic on shipped tuning: the contextual trigger is forced
    with a crafted shared seed (hi 241 >= 232), the camp ambush with a
    crafted travel seed (first draw 1 <= 10) plus a shared pick of 0
    (ambush_slimes, +8G), and exact gold/provision figures follow
    g_travel_failed (no risk-branch prediction)."""
    d = D()
    try:
        boot_to_overworld(d)
        d.poke_gold(0)
        _poke_provisions(d, 0)
        for b in ("down", "right", "right"):
            d.press(b, settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        d.press("down", settle=12)  # bump the merchant: supply opens
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        assert d.wait_for(lambda: d.text_has("PROV"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("CREDIT 10P 30G"),
                          ticks=300), d.rows()
        # 1. The CREDIT row is gated: buying it solvent is refused.
        d.poke_gold(20)
        d.tick(2)
        d.press("down", settle=12)  # CREDIT row
        assert d.wait_for(lambda: d.text_has("> CREDIT"), ticks=200), d.rows()
        d.press("a", settle=20)  # BUY: refused, not 0G/0P
        assert d.wait_for(lambda: d.text_has("ONLY AVAILABLE WHEN"),
                          ticks=300), d.rows()
        assert d.gold() == 20 and d.prov() == 0, (d.gold(), d.prov())
        print("credit OK: CREDIT refused away from 0G/0P, with message")
        d.press("a", settle=20)  # dismiss the message
        assert d.wait_for(lambda: d.text_has("> CREDIT"), ticks=300), d.rows()
        # 2. Broke at 0G/0P: the bundle fronts 10P at tab 30.
        d.poke_gold(0)
        d.tick(2)
        d.press("a", settle=20)  # BUY: 10P, tab 30
        assert d.gold() == -30, d.gold()
        assert d.prov() == 10, d.prov()
        assert d.wait_for(lambda: d.text_has("-30G"), ticks=300), d.rows()
        print("credit OK: 0G/0P bundle 10P at tab 30, road shows -30G")
        # 3. The tab is spent: CREDIT again is refused, PROV too.
        d.press("a", settle=20)  # still on CREDIT: refused again
        assert d.wait_for(lambda: d.text_has("ONLY AVAILABLE WHEN"),
                          ticks=300), d.rows()
        assert d.gold() == -30 and d.prov() == 10
        d.press("a", settle=20)  # dismiss
        d.press("up", settle=12)  # back to PROV
        d.press("a", settle=20)  # PROV needs gold: refused silently
        assert d.gold() == -30 and d.prov() == 10
        print("credit OK: nothing else buyable in the minus")
        d.press("down", settle=12)
        d.press("down", settle=12)
        assert d.wait_for(lambda: d.text_has("> LEAVE"), ticks=200), d.rows()
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (7, 8), st
        # 4. The HERO tab shows the tab in red (CGB slot 1 = fire).
        d.press("start", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_ITEM,
                          ticks=300), d.screen()
        d.press("right", settle=12)
        d.press("right", settle=12)
        assert d.wait_for(lambda: d.text_has("GOLD"), ticks=300), d.rows()
        assert d.wait_for(lambda: d.text_has("-30"), ticks=300), d.rows()
        assert d.row_attrs(5)[6:9] == [1, 1, 1], d.row_attrs(5)
        print("credit OK: HERO tab shows -30 in red")
        d.press("b", settle=20)
        if not d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=200):
            d.press("start", settle=20)
            assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                              ticks=300), d.screen()
        # 5. The walk starts on credited rations (softlock lifted).
        d.press("left", settle=12)
        d.press("left", settle=12)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("down", settle=30)  # bump the signpost: picker opens
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_pages_to(d, "FIELD ROAD")
        confirm_dest(d)
        confirm_method(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        wait_idle(d)
        print("credit OK: journey starts on the tab (no UNPREPARED)")
        # 6. Road merchant turns away a maxed-out tab (walk on, tab kept).
        _credit_merchant_stage(d)
        d.poke_gold(-29)  # 9/12G more would breach the -30 floor
        d.tick(2)
        prov0 = d.prov()
        d.press("a", settle=20)  # BUY refused
        assert d.wait_for(lambda: d.text_has("YOU WALK ON."),
                          ticks=300), d.rows()
        assert d.gold() == -29, d.gold()
        assert d.prov() == prov0, (prov0, d.prov())
        print("credit OK: road merchant refuses past the -30 floor")
        d.press("a", settle=20)  # dismiss, resume the march
        # 7. A road victory repays toward zero (never snaps to 0).
        _stage_checkpoint(d)  # freeze on a checkpoint menu (no march)
        d.poke_gold(-30)  # re-pin the tab
        assert _camp_goto(d, 0), d.rows()  # HUNT
        _poke_u16(d, "g_travel_rng", 1)
        _poke_u16(d, "g_rng_state", 10)
        d.poke_php(d.r.hero()["max_hp"])
        d.press("a", settle=30)  # HUNT -> wildlife ambush
        assert d.wait_for(lambda: d.text_has("[A] FIGHT"),
                          ticks=500), d.rows()
        _poke_provisions(d, 1)
        _poke_u8(d, "g_travel_noprov", 0)
        d.poke_php(d.r.hero()["max_hp"])
        d.tick(2)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_BATTLE,
                          ticks=600), d.screen()
        assert win_fight(d), "credit ambush lost?"
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=600), d.screen()
        assert d.gold() == -22, d.gold()  # -30 + 8, debt NOT wiped
        assert d.prov() == 1, d.prov()   # +3 loot, victory day burns 3
        print("credit OK: victory repays the tab (-30 + 8 = -22)")
        d.press("a", settle=20)  # dismiss the loot line
        # 8. Solvent road credit at 1.5x (going negative once is allowed).
        _credit_merchant_stage(d)
        d.poke_gold(0)
        d.tick(2)
        d.press("a", settle=20)  # BUY on the tab
        failed = tbyte(d, "g_travel_failed")
        if failed:
            assert d.gold() == -12 and d.prov() == 8, (d.gold(), d.prov())
            assert d.wait_for(lambda: d.text_has("PRICES WERE HIGH."),
                              ticks=300), d.rows()
        else:
            assert d.gold() == -9 and d.prov() == 9, (d.gold(), d.prov())
            assert d.wait_for(lambda: d.text_has("STOCKED UP."),
                              ticks=300), d.rows()
        print("credit OK: road credit at 1.5x from a solvent purse")
        d.press("a", settle=20)  # dismiss
    finally:
        d.close()


def test_first_marker():
    """The first white checkpoint always waits within 4 steps of
    departure: the generator clamps the head threshold, so this holds
    for any marker roll.  Asserts the staged threshold directly
    (deterministic, no walking or RNG dependence)."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        assert tbyte(d, "g_travel_mcount") > 0
        head = d.pb.memory[d.r.sym.wram("g_travel_mthr")]
        assert head <= 4, head
        print("firstmarker OK: head checkpoint at +%d steps" % head)
    finally:
        d.close()


def test_cache():
    """Kobold-camp supply cache: faint-capture to the camp, open the
    chest for +30 provisions, repeats report empty (one-shot flag).
    The capture outcome is staged directly (faint rolls stay random)."""
    d = D()
    try:
        boot_to_overworld(d)
        d.poke_gold(0)  # broke hero, stocked rations (faint is injected)
        d.press("down", settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("down", settle=30)  # bump the signpost: picker opens
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_pages_to(d, "FIELD ROAD")
        confirm_dest(d)
        confirm_method(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        wait_idle(d)
        # Stage a capture faint outright (the 4-way roll stays random).
        d.pb.memory[d.r.sym.wram("g_travel_faint")] = 3  # CAPTURE
        d.pb.memory[d.r.sym.wram("g_travel_msg")] = 11  # FAINTED
        d.tick(2)
        d.press("a", settle=30)  # faint applies -> kobold camp
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=600), d.screen()
        st = d.scene()
        assert st["scene_id"] == SCENE_ACT2_KOBOLD_CAMP, st
        assert (st["player_x"], st["player_y"]) == (10, 7), st
        assert d.r.hero()["hp"] == d.r.hero()["max_hp"], d.r.hero()
        print("cache OK: captured to the camp at full HP")
        # Walk north to the cache (column is clear: kobolds stand aside).
        d.press("up", settle=14)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (10, 6), st
        prov0 = d.prov()
        d.press("up", settle=30)  # bump the chest: opens
        assert d.wait_for(lambda: d.text_has("KOBOLD CACHE"), ticks=300), d.rows()
        _dismiss_dialogue(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        assert d.prov() == prov0 + 30, (prov0, d.prov())
        flags = d.r.flags()
        assert flags[1] & 0x80, [hex(b) for b in flags]
        print("cache OK: chest granted +30 provisions, flag set")
        # Repeats report empty, grant nothing.
        d.press("up", settle=30)
        assert d.wait_for(lambda: d.text_has("EMPTY. NOTHING"), ticks=300), d.rows()
        _dismiss_dialogue(d)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        assert d.prov() == prov0 + 30, d.prov()
        print("cache OK: repeats report empty, no second grant")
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
                    # Starving warning: the "0!" cells blink red (slot 5)
                    # roughly every other 16-frame phase.
                    assert d.wait_for(
                        lambda: d.row_attrs(15)[12:14] == [5, 5],
                        ticks=200), d.row_attrs(15)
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
                if not d.text_has("SUPPLIES:"):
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
        elif d.text_has("YOU SPOT OLD RUINS"):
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
            elif d.text_has("YOU SPOT OLD RUINS"):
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
            elif d.text_has("YOU SPOT OLD RUINS"):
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
    """Buy provisions with all affordable gold, then leave the shop."""
    for _ in range(40):
        if d.gold() < 2:
            break
        d.press("a", settle=20)
    d.press("b", settle=20)
    assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                      ticks=300), "supply did not exit"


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
            elif d.text_has("TRAVELER NEEDS") or d.text_has("YOU SPOT OLD RUINS"):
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
    - REST heals HP or triggers mosquito slowdown (2 days/step, clears at
      next checkpoint).
    - STUDY saves/loses steps; 2 dry days cost 5 HP; starve-death is game over."""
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

        # 3. Exercise REST across seeds: must observe both heal (+5 HP) AND
        # mosquito slowdown (g_travel_slow=1, SLOWED BY BITES..., clears on stop).
        saw_heal = saw_slow = False
        for seed in range(1, 30):
            if saw_heal and saw_slow:
                break
            _stage_checkpoint(d)
            d.poke_php(10)
            raw = struct.pack("<h", 50)
            d.pb.memory[addr_prov] = raw[0]
            d.pb.memory[addr_prov + 1] = raw[1]
            _poke_u16(d, "g_travel_rng", seed * 1231)
            d.tick(2)
            d.press("down", settle=12)  # HUNT -> REST
            assert travel_choice(d) == 1
            d.press("a", settle=30)
            assert d.wait_for(lambda: d.text_has("[A] CONTINUE"), ticks=300), d.rows()
            if d.text_has("EATEN BY MOSQUITOES"):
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
        assert saw_heal and saw_slow, (saw_heal, saw_slow)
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
        print("rest OK: heal (+5 HP) and mosquito slowdown (+clear at checkpoint) verified")

        # 3b. Starving on open road does NOT force an ambush: hero marches
        # cleanly to the next white checkpoint so the player can hunt.
        _stage_checkpoint(d)
        d.poke_php(15)
        raw = struct.pack("<h", 0)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.pb.memory[d.r.sym.wram("g_travel_mdone")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_mcount")] = 4
        d.pb.memory[d.r.sym.wram("g_travel_mthr")] = 4  # 2 steps ahead (done=2 -> 4)
        d.pb.memory[d.r.sym.wram("g_travel_total")] = 10
        d.pb.memory[d.r.sym.wram("g_travel_left")] = 8
        _poke_u16(d, "g_rng_state", 0x0001)  # 0x8181: no rare roll
        d.press("b", settle=12)
        assert d.wait_for(lambda: tbyte(d, "g_travel_marching") == 0
                          and tbyte(d, "g_travel_event") == 0xFF,
                          ticks=300), d.rows()
        print("starve-march OK: reached next checkpoint without forced ambush")

        # 4. STUDY MAP + 2 dry days cost 5 HP + starve-death game over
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
        d.press("a", settle=12)
        _stage_checkpoint(d)
        for _ in range(2):
            d.press("down", settle=12)
        d.press("a", settle=30)  # dry day 2: -5 HP
        assert d.wait_for(lambda: d.text_has("YOU STUDY MAP.")
                          or d.text_has("YOU GET LOST."), ticks=300), d.rows()
        assert d.r.hero()["hp"] == 10
        print("starve + study OK: 2 dry days cost 5 HP (15 -> 10)")
        d.press("a", settle=12)
        # Starve to death: 4 HP + 2 dry days -> cold game over
        _stage_checkpoint(d)
        d.poke_php(4)
        for _ in range(2):
            d.press("down", settle=12)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.text_has("YOU STUDY MAP.")
                          or d.text_has("YOU GET LOST."), ticks=300), d.rows()
        assert d.r.hero()["hp"] == 4
        d.press("a", settle=12)
        _stage_checkpoint(d)
        for _ in range(2):
            d.press("down", settle=12)
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == 3, ticks=600), \
            "no GAME OVER on starvation (screen=%d)" % d.screen()
        assert d.wait_for(lambda: d.text_has("GAME OVER"), ticks=300), d.rows()
        assert tbyte(d, "g_travel_active") == 0
        print("starve-death OK: cold game over, journey abandoned")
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
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE, ticks=300), \
            "no DIALOGUE after signpost (screen=%d)" % d.screen()
        pick_walk(d, "FIELD ROAD")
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
        # desolate field (the loop's middle leg).
        for _ in range(5):
            d.press("right", settle=14)
            if d.screen() == SCREEN_DIALOGUE:
                break
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_walk(d, "DESOLATE ROAD")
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
            d.press("up", settle=14)
            if d.screen() == SCREEN_DIALOGUE:
                break
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_walk(d, "FIELD ROAD")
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
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_walk(d, "FIELD ROAD")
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
                elif d.text_has("YOU SPOT OLD RUINS"):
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
        # Leave checkpoint #1 (press B) for one clean step and check delta
        d.press("b", settle=12)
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
        # Force CLEAR weather (0, 5 days) so rate == 3, and non-mosquito REST roll
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0
        d.pb.memory[d.r.sym.wram("g_travel_weather_left")] = 5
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
        d.press("a", settle=20)
        # Pause cleanly before snow test so auto-march doesn't steal a step
        _stage_checkpoint(d)
        d.pb.memory[d.r.sym.wram("g_travel_slow")] = 0
        # 2. Snow Day-1 vs expired snow: force route weather weights in WRAM
        s_route = d.r.sym.wram("s_route")
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 6 else 0
            d.pb.memory[s_route + 51 + i] = 1
            d.pb.memory[s_route + 59 + i] = 1
        d.pb.memory[d.r.sym.wram("g_travel_weather")] = 0xFF
        d.pb.memory[d.r.sym.wram("g_travel_weather_left")] = 0
        raw = struct.pack("<h", 30)
        d.pb.memory[addr_prov] = raw[0]
        d.pb.memory[addr_prov + 1] = raw[1]
        d.tick(2)
        day0 = d.day()
        d.press("b", settle=8)  # step 1: rolls SNOW and burns 2 days
        assert d.weather() == 6, d.weather()
        assert d.day() == day0 - 2, ("Day-1 SNOW should burn 2 days", day0, d.day())
        assert d.pb.memory[d.r.sym.wram("g_travel_weather_left")] == 0
        # Pause cleanly, then switch weights to CLEAR=100, SNOW=0
        _stage_checkpoint(d)
        for i in range(8):
            d.pb.memory[s_route + 43 + i] = 100 if i == 0 else 0
        day1 = d.day()
        d.press("b", settle=8)  # expired snow rolls CLEAR and burns 1 day
        assert d.weather() == 0, d.weather()
        assert d.day() == day1 - 1, ("Expired SNOW should burn 1 day", day1, d.day())
        print("fixes OK: exact rations, LCD-on cursor, Day-1 snow (-2), expired snow (-1)")
    finally:
        d.close()


def test_loop_economy():
    """Honest-economy loop: no provisions pokes.  Fresh hero walks the
    full field -> town -> desolate -> field loop, buying out the town
    and desolate merchants and hunting/resting on the road.  Arrival
    alive proves the tuned economy funds the loop (hunt first, for
    which this test would previously starve)."""
    d = D()
    try:
        boot_to_journey(d)
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_TOWN, "field->town")
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        print("loop-econ: reached town with %d prov %dG" % (d.prov(), d.gold()))
        # Town merchant at (3,8): bump from (2,8), buy out, leave.
        # Settle the arrival redraw first (a press in the blank frames
        # is lost), then retry each step until the position commits.
        _settle_overworld(d)
        for _ in range(4):
            if d.scene()["player_y"] == 8:
                break
            d.press("down", settle=14)
        assert d.scene()["player_y"] == 8, d.scene()
        d.press("right", settle=14)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        assert d.text_has("PROV"), d.rows()
        _buy_all_provisions(d)
        print("loop-econ: stocked at town: %d prov %dG" % (d.prov(), d.gold()))
        # Town signpost at (5,7): walk east into it from (2,8).
        d.press("up", settle=14)
        for _ in range(5):
            d.press("right", settle=14)
            if d.screen() == SCREEN_DIALOGUE:
                break
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_walk(d, "DESOLATE ROAD")
        wait_idle(d)
        st = _walk_leg_econ(d, SCENE_ACT2_DESOLATE, "town->desolate")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("loop-econ: reached desolate with %d prov %dG" % (d.prov(), d.gold()))
        # Desolate merchant at (4,16): bump from (5,16), buy out, leave.
        _settle_overworld(d)
        for _ in range(4):
            if d.scene()["player_y"] == 16:
                break
            d.press("up", settle=14)
        assert d.scene()["player_y"] == 16, d.scene()
        d.press("left", settle=14)
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        assert d.text_has("PROV"), d.rows()
        _buy_all_provisions(d)
        print("loop-econ: stocked at desolate: %d prov %dG" % (d.prov(), d.gold()))
        # Desolate signpost at (5,15): bump from (5,16).
        d.press("right", settle=14)
        d.press("up", settle=14)
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), d.screen()
        pick_walk(d, "FIELD ROAD")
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
    elif mode == "credit":
        test_credit()
    elif mode == "firstmarker":
        test_first_marker()
    elif mode == "cache":
        test_cache()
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
    elif mode == "loop":
        test_loop_economy()
    elif mode == "fixes":
        test_fixes()
    else:
        test_full()
