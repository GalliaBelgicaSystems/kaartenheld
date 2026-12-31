"""Capture travel-demo journey screens with the new tile chrome.

Drives: field boot -> signpost voyage board (board + buy shot) -> WALK
-> journey march + camp IDLE (chrome buttons shot) -> HERO gear tab.
Saves to screenshots/review/.
Usage: python3 tools/capture_travel_chrome.py (inside nix develop).
"""
import os
import sys

sys.path.insert(0, os.path.join("tools"))
from verify_travel_demo import (D, boot_to_signpost, wait_board,
                                board_goto, board_go_walk, march_out,
                                BOARD_BOOTS, BOARD_LEAVE,
                                SCREEN_OVERWORLD, SCREEN_ITEM)

OUT = os.path.join("screenshots", "review")


def shot(d, name):
    d.tick(30)
    path = os.path.join(OUT, name)
    d.pb.screen.image.save(path)
    print("saved %s" % path)
    for r in d.rows():
        if r.strip():
            print("  |%s|" % r)


def main():
    os.makedirs(OUT, exist_ok=True)
    d = D()
    try:
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        shot(d, "travel-chrome-board.png")
        board_go_walk(d)
        assert d.wait_for(lambda: d.text_has("TRAVELING"), ticks=300), d.rows()
        march_out(d)
        d.tick(2)  # open road, before the first auto-step (cost row shows)
        shot(d, "travel-chrome-march.png")
        d.tick(150)  # auto-march reaches the first white dot and waits
        shot(d, "travel-chrome-idle.png")
    finally:
        d.close()
    # Second session: board gear buy + HERO gear list (fresh hero, no
    # journey state to disturb the chrome shots above).
    d = D()
    try:
        boot_to_signpost(d)
        d.press("a", settle=20)
        wait_board(d)
        board_goto(d, BOARD_BOOTS)
        d.press("a", settle=20)  # buy boots (100 -> 50G)
        assert d.wait_for(lambda: d.text_has("BOOTS MAX"),
                          ticks=300), d.rows()
        shot(d, "travel-chrome-board-bought.png")
        board_goto(d, BOARD_LEAVE)
        d.press("a", settle=20)
        assert d.wait_for(lambda: d.screen() == SCREEN_OVERWORLD,
                          ticks=300), d.screen()
        d.press("start", settle=20)  # quick screen
        assert d.wait_for(lambda: d.screen() == SCREEN_ITEM,
                          ticks=300), d.screen()
        for _ in range(10):
            if d.text_has("GEAR"):
                break
            d.press("right", settle=20)
        assert d.text_has("GEAR"), d.rows()
        shot(d, "travel-chrome-hero-gear.png")
        d.press("b", settle=20)
    finally:
        d.close()


if __name__ == "__main__":
    main()
