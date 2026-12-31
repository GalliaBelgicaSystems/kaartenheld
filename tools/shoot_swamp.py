#!/usr/bin/env python3
"""Capture screenshots/sweep-act2_swamp.png for act2_swamp (scene 56).

Drives the travel-demo ROM on the honest path: new game -> field merchant
(stock up) -> signpost GO -> field->town leg -> port-town merchant (stock
up) -> signpost GO -> town->swamp leg -> arrival at the swamp spawn (5,17).
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "walkthrough"))

from verify_travel_demo import (
    D, boot_to_merchant, wait_shop, _buy_provisions, board_goto,
    BOARD_LEAVE, wait_board, board_go_walk, select_foot, _walk_leg_econ,
    _settle_overworld, SCENE_ACT2_PORT_TOWN, SCENE_ACT2_SWAMP, SCREEN_OVERWORLD,
)

OUT = REPO / "screenshots" / "sweep-act2_swamp.png"


def shot(d, path, label):
    d.tick(60)  # let the reveal and camera scroll settle
    d.pb.screen.image.save(str(path))
    st = d.scene()
    print("%s -> %s (scene=%s pos=(%s,%s))" % (
        label, path.name, st["scene_id"], st["player_x"], st["player_y"]))


def main():
    # Fresh boot: a stale battery save would occupy slot 1 and the
    # NEW GAME path would never reach INTRO.
    ram = REPO / "build" / "kaartenheld-travel-demo.gb.ram"
    ram.unlink(missing_ok=True)
    d = D()
    try:
        # Leg 1: field -> port town
        boot_to_merchant(d)
        d.press("down", settle=20)
        wait_shop(d)
        _buy_provisions(d, 6)
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=300), d.screen()
        d.press("left", settle=20)
        d.press("left", settle=20)
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("down", settle=20)
        wait_board(d)
        board_go_walk(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_PORT_TOWN, "field->town")
        assert (st["player_x"], st["player_y"]) == (2, 7), st
        _settle_overworld(d)

        # Leg 2: port town -> swamp
        d.press("right", settle=20)
        d.press("down", settle=20)
        wait_shop(d)
        _buy_provisions(d, 10)
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD, ticks=300), d.screen()
        d.press("right", settle=20)
        d.press("right", settle=20)
        wait_board(d)
        board_go_walk(d)
        assert d.wait_for(lambda: d.text_has("TRAVEL"), ticks=300), d.rows()
        select_foot(d)
        st = _walk_leg_econ(d, SCENE_ACT2_SWAMP, "town->swamp")
        assert (st["player_x"], st["player_y"]) == (5, 17), st
        print("arrived at swamp spawn")
        _settle_overworld(d)
        shot(d, OUT, "arrival")
    finally:
        d.pb.stop()
        ram.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
