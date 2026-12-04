"""Travel-demo HERO gear capture shot (review aid, never CI-gated).

Stages max-tier road gear, opens the HERO tab, and saves the frame:
material names + durability per slot (LEATHER/MITHRIL/OIL at 100).
Staging writes the same GameState variables the shop buy path fills,
so the render path is the real one.

Output lands in screenshots/review/ and is registered in
review/manifest.json; the --clean prune keeps that directory honest.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tools"))

from verify_travel_demo import (D, boot_to_overworld, _poke_slot,  # noqa: E402
                                _poke_lantern, _hero_open, _hero_row)

SHOT = "hero-gear-names.png"


def main():
    d = D()
    try:
        boot_to_overworld(d)
        _poke_slot(d, 15, 3, 100)    # leather boots
        _poke_slot(d, 16, 3, 100)    # mithril umbrella
        _poke_lantern(d, 2, 100)     # oil lamp
        _hero_open(d)
        for label in ("BOOTS", "UMBRELLA", "LANTERN"):
            print(_hero_row(d, label))
        for _ in range(30):
            d.tick(1)
        out = os.path.join(REPO, "screenshots", "review", SHOT)
        d.pb.screen.image.save(out)
        print("saved %s" % out)
    finally:
        d.close()


if __name__ == "__main__":
    main()
