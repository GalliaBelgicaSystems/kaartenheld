# Travel gear definitions

`boots.json`, `umbrella.json`, `lantern.json` are the single source
of truth for travel-gear tuning: tiers (id, display name), shop price
in gold, usage percent spent per burned travel day, and per-tier effect
params (boot step-shave shifts, umbrella rain-tax/hunt modes,
lantern rain-blowout flag and study cushion). The ROM never
hardcodes these numbers.

`tools/screen_compiler/gear_compile.py` validates the files (tier
ids, ranges, per-slot params) and emits per-bank tables:

- `src/game/gear_tiers_generated.h` (counts only; every bank),
- `src/game/gear_shop_generated.h` (prices; bank-8 supply shop),
- `src/game/gear_logic_generated.h` (usage + effect params;
  bank-11 travel logic),
- `src/game/gear_names_generated.h` (HERO-tab names; bank-15
  gear overlay).

Banks cannot share ROM data, so each include emits its own copy.
Tier 0 (unowned/legacy flat bit) is not a table row; the code
handles it directly. Run `make gear` after editing, `make
gear-check` to fail loudly on drift, `make gear-selftest` for the
compiler's own checks.
