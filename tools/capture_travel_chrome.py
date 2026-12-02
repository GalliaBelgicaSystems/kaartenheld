"""Capture travel-demo journey screens with the new tile chrome.

Drives: field boot -> signpost dialogue -> destination row (method
pick shot) -> WALK -> camp IDLE (chrome buttons shot). Saves to
screenshots/review/.
Usage: python3 tools/capture_travel_chrome.py (inside nix develop).
"""
import os
import sys

sys.path.insert(0, os.path.join("tools"))
from verify_travel_demo import (D, boot_to_overworld, pick_pages_to,
                                confirm_dest, SCREEN_DIALOGUE,
                                SCREEN_OVERWORLD,
                                SCREEN_JOURNEY, SCREEN_ITEM)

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
        boot_to_overworld(d)
        st = d.scene()
        d.press("down")
        st = d.scene()
        assert (st["player_x"], st["player_y"]) == (5, 8), st
        d.press("a", settle=30)
        assert d.wait_for(lambda: d.screen() == SCREEN_DIALOGUE,
                          ticks=300), "no DIALOGUE (screen=%d)" % d.screen()
        pick_pages_to(d, "FIELD ROAD")
        confirm_dest(d)  # destination confirmed -> method row
        assert d.wait_for(lambda: d.text_has("< WALK"), ticks=300), d.rows()
        shot(d, "travel-chrome-method.png")
        d.press("a", settle=0)  # WALK (default) -> journey marching
        assert d.wait_for(lambda: d.text_has("TRAVELING"), ticks=300), d.rows()
        d.tick(2)  # open road, before the first auto-step (cost row shows)
        shot(d, "travel-chrome-march.png")
        d.tick(150)  # auto-march reaches the first white dot and waits
        shot(d, "travel-chrome-idle.png")
    finally:
        d.close()
    # Second session: supply shop + HERO gear list (fresh hero, no
    # journey state to disturb the chrome shots above).
    d = D()
    try:
        boot_to_overworld(d)
        st = d.scene()
        for b in ("down", "right", "right"):
            d.press(b, settle=20)
        d.press("down", settle=12)  # bump the merchant: supply opens
        assert d.wait_for(lambda: d.screen() == SCREEN_JOURNEY,
                          ticks=300), d.screen()
        assert d.wait_for(lambda: d.text_has("SUPPLY"), ticks=300), d.rows()
        shot(d, "travel-chrome-supply.png")
        d.press("down", settle=12)  # BOOTS row
        d.press("a", settle=20)  # buy boots (100 -> 50G)
        assert d.wait_for(lambda: d.text_has("BOOTS OWNED"),
                          ticks=300), d.rows()
        shot(d, "travel-chrome-supply-bought.png")
        d.press("b", settle=20)  # leave the shop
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
