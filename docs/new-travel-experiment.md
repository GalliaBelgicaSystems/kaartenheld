# Travel ticks — 24h cycle plan

Status: PLAN (Dec 2026). This replaces the previous day/night-legs
design completely. The legs/daylight/dawn-camp/study-carry/nightfall-
choice/ambient implementation lives on branch `experiment-new-travel`
and is abandoned; nothing is salvaged except the event pool data and
the voyage board. This doc is the new build record.

## 1. Goal

A trip is a chain of step markers (white dots on the strip — one
dot per marker). Each 24h cycle is a fixed number of **ticks**
(1 tick = 1 hour); the hero strides toward the upcoming dot and
reaching it IS the camp: safe sleep by day. If night falls mid-leg
the march stops and the hero chooses: press on through the dark
(high ambush risk) or make camp rough on the spot. Trip days count
UP (DAY n); the road's Day estimate is indicative only — shortcuts
and delays change the actual count, which settles against the
global Convergence countdown once, at arrival.

## 2. Core loop

```text
DAWN:   "You wake up, what are you going to do?" -> A ->
        morning menu (HUNT / STUDY / RAID / MARCH chrome
        buttons). The next marker's distance is rolled
        (random per leg, §3).
MARCH:  auto-march or B, 1 tick per micro-step, hero strides
        dot to dot (geometric: covers the remaining distance
        over the remaining ticks, lands exactly; each tick's share
        walks one pixel at a time across the tick's 16 frames, so
        every hour is visibly walked).
MARKER: reached by day -> "You've reached a safe camp. You
        sleep safely." -> A -> camp decision menu: STAY the night
        (day + night pass), HUNT around the fire (while tick + 6
        fits before nightfall), STUDY the route (while tick + 4
        fits; banks a shortcut off the next dawn roll), PROV buy
        if a quartermaster is here, or CONTINUE marching at once
        (rolls the next leg, burns nothing) -> sleep / march on.
NIGHT:  clock passes the day ticks mid-leg -> "The sun is down.
        N more hours to reach camp. PRESS ON / MAKE CAMP":
        press on (march through, ~44% ambush per tick) or
        sleep rough on the spot (half heal, unlit ~1/3 ambush).
        Pressing on through the whole clock burns the night
        as a full day and dawns into the morning menu.
```

One micro-step always costs exactly 1 tick, auto or B (B keeps its
identical-cost rule). The clock reads 24h time from the 06:00 dawn
(Time: 06:00 → 22:00 day, night to 06:00; snow days run 06:00–14:00).

## 3. Numbers (starting tuning, retune by playtesting)

| Thing | Ticks |
|---|---|
| 24h cycle | 24 total: **16 day + 8 night** (dawn 06:00,
  nightfall 22:00; clock shows Time: HH:00) |
| Day counter | trip DAYS counts **up** all trip (dawns + victory
  days); settles against the global Convergence countdown
  once, at arrival (floored at 0, arms the Lord) |
| Road estimate | route-authored `days` (indicative; board shows
  DAYS ~N and NEED ~rate×N) |
| Marker distance | **random per leg**, rolled at dawn from the
  per-route range (field road 10–18 in 2 legs: usually camps by
  day, sometimes strands; desolate road 12–20 in 2 legs: long
  legs strand the march outdoors) |
| Rations | hero starts with **4** provisions (no minimum gate to walk;
  day 1 opens the morning menu so you can HUNT, STUDY, or RAID
  immediately before choosing CONTINUE); every road burns **4-5/day** by leg
  (field legs 4, town-desolate 5, snow doubles); the quartermaster
  and the signpost both sell at the leg price (**8G** field legs,
  **10G** past town) |
| Snow day | day portion **8** instead of 16 |
| Boots shave | the existing proportional shift tables apply to
  the roll (better boots shave more; bare/worn feet shave
  nothing); result floored at 3 |
| HUNT | spends 6, advances 3, yields provisions, eats 2 |
| STUDY | spends 4, may shortcut the remaining distance |
| Morning RAID | suspends into the route's same-biome arena (leave from any map edge once 80% of foes are defeated; +1 day burn on exit -- the raid costs exactly one day, no marker progress) |
| Camp HUNT | spends 6, forages like the morning hunt (same tables,
  same 1-prov effort) but no marker progress (excursion
  returns) and no ambush/injury; gated on tick + 6 fitting
  the day |
| Camp STUDY | spends 4, banks the route's study-save roll for the
  next dawn (applied after the boots shave, floored at 0);
  gated on tick + 4 fitting the day |

A short marker (≤ day ticks left) usually finishes by day; a
long marker (> day ticks) guarantees a night choice outdoors
mid-leg — press on through the dark or sleep rough, then keep
marching the same marker. Boots shave the rolled distance through
the existing shift tables (kept data-driven, not hardcoded); snow
halves the day portion, so the same marker that was safe in clear
weather strands you in the snow.

## 4. Menus

### Arrival camp (marker reached by day)

"You've reached a safe camp. You sleep safely." A continues into
the camp decision menu:

- **STAY** — safe sleep: full heal, burn the day's rations at
  today's rate, trip DAYS +1, next dawn ("You wake up, what are
  you going to do?" -> A -> morning menu).
- **HUNT** — a 6-tick forage around the fire (same yield tables as
  the morning hunt, same 1-provision effort), but the party comes
  back: no marker progress, no roadside ambush or injury. Only
  offered while tick + 6 still fits before nightfall; the menu
  persists after, so STAY follows when the day is spent.
- **STUDY** — 4 ticks poring over the route at the fire, banking
  the route's study-save roll as a shortcut off the NEXT dawn's
  marker roll (consumed there, floored at zero). Only offered
  while tick + 4 fits before nightfall.
- **PROV** — quartermaster quantity buy at the route price, but
  **only if this marker has one**. Merchant presence is per-marker
  route data: some camps are trading posts, some are just a fire
  and bedrolls. Closed at night is moot — arrival camps only happen
  by day.
- **CONTINUE** — march on at once: rolls the next marker leg and
  resumes walking on the same tick, with no heal and no day burned.
  Always offered (pressing on into the dark opens the night choice
  as usual).

### Morning (every dawn, safe or rough)

HUNT / STUDY / RAID / MARCH as chrome tile buttons (left to
right, in that order), cursor-highlighted; the clock shares row 16
with the forecast pointer (`DAY2 T6 SUN M8` + pointer cells):

- **HUNT** — spend 6 ticks, advance 3 toward the marker, gain
  provisions (forage yield from the route's `hunt` tuning,
  jackpot kept), consume 1 provision for the effort. Time for
  food at a bad exchange rate — the knob for starving trips.
- **STUDY** — spend 4 ticks poring over the route, roll a
  shortcut from the route's `study_save` range that shrinks the
  remaining ticks to the marker. No detours, no provisions cost:
  time is the cost now.
- **RAID** — storm the route's same-biome arena: suspend
  the journey and load the arena zone at its compiled
  spawn (own music track). Arena fights are ordinary world
  battles (fleeing works, victories pay loot and return to the
  arena). Walk off any map edge to leave; the way out stays shut
  until 80% of the arena's hostiles are defeated (borders act as
  solid walls until cleared). Leaving resumes the journey with +1 trip day
  burned -- that day is the whole raid cost (no tick spend on
  entry; starving parties faint on the way out). No marker
  progress either way.
- **MARCH** — resume walking (B anywhere is the same: one
  micro-step, one tick, identical cost as always).

## 5. Night and rough sleep (a choice, not forced)

The moment a march tick lands past the day portion (tick 16, or 8
on snow days) without reaching a marker, the march stops: "The
sun is down." N more hours to reach camp — PRESS ON or MAKE CAMP.

- **PRESS ON** — march through the dark. Every night tick rolls
  a high ambush (~44%, up from ~1/3); reaching the camp (or the
  destination) works exactly like a day arrival. Marching the whole
  clock round burns the night as a full day and dawns into the
  morning menu (tired, unhealed, but alive).
- **MAKE CAMP** — rough sleep on the spot (half heal rounded
  down; unlit ~1/3 night ambush, up from 1/5; the day burns; next
  dawn shows the morning menu with the marker still ahead).

B anywhere makes camp (the safe default).

## 6. Events: random encounters only, zero flavour

One roll per micro-step over the route's existing pool, weights
unchanged. The pool is: ambush battles, ruins offers (visit or
walk on), NPC meetings (merchant shares, traveler help, and the
rest). Event `delay` fields already price in micro-steps, so they
become tick costs with no conversion; `days`/`victory_days` keep
burning whole Convergence days. The ambient/flavour kind, its
bank-17 table, its paint, and its tests are deleted outright —
staging one pinned line per leg was the opposite of this design.

## 7. What gets deleted

- Ambient system (kind, table, paint, compiler support, tests).
- Daylight budget, NIGHTFALL banner/choice, slow night marching.
- Dawn camp as a separate screen (dawn shows the morning menu).
- Study carry/detour machinery (study becomes spend-ticks-
  maybe-shortcut, resolved immediately).
- The retired HUNT/REST/STUDY checkpoint bodies stay retired;
  HUNT returns in the new morning-menu form above.
- Quartermaster-at-every-camp (merchant becomes per-marker data).

## 8. HUD

The daylight bar goes away. The journey chrome shows a clock:
`DAY n`, hour tick, sun/moon, and ticks to the marker
(`MARKER IN N`). Provisions + burn rate stay exactly as today;
the voyage board, NEED preview, and forecast strip are untouched:
every trip day still has its own forecast, the board previews the
coming days, and each dawn rolls that day's forecasted condition.

## 9. Observability and tests

Telemetry stays append-only but the vocabulary changes to the new
model: DAY_STARTED, MARKER_REACHED, ROUGH_SLEEP (forced),
HUNT/STUDY results, TICK-carried event staging. Snapshot exposes
the clock tick, ticks-to-marker, and marker merchant presence —
no byte-layout promises, same as before.

Verifier modes are rewritten for the tick model (deterministic
seeds, runtime pool forcing as established):

- tick clock: marching burns 1/16 day per step, B identical;
- marker by day: clean ticks reach camp, arrival text shows,
  STAY tallies the trip day;
- camp decisions: STAY/HUNT/STUDY/PROV/CONTINUE rows by day
  (PROV on traders, CONTINUE always); HUNT forages (+6 ticks, no
  progress), STUDY banks a next-dawn shortcut (+4 ticks), CONTINUE
  rolls the next leg and marches on with no day burned; outings
  hide past their daylight budget, dusk camps offer STAY only,
  the bank applies at the next dawn;
- night choice: past tick 16 the march stops with THE SUN IS
  DOWN + N MORE HOURS; PRESS ON marches through (seeded ambush),
  MAKE CAMP sleeps rough (half heal, trip tally, carryover);
- morning menu: chrome HUNT/STUDY/RAID buttons + MARCH (cursor
  tiles asserted), hunt (+6 ticks, +3 progress, net food),
  study (+4 ticks, shortcut), raid (same-biome arena
  detour gated on clearing 80% of the camp, +1 day on exit), march resumes;
  wake text dismisses into the menu;
- merchant sometimes: PROV present/absent per marker data
  (trader camps: cursor/quantity/bulk-buy/poor/full/sleep-then-dawn;
  plain camps show STAY/HUNT/STUDY only);
- events: ambush / ruins / merchant stage from the pool, delays
  cost ticks, no flavour lines anywhere (grep the suite);
- snow: 8-tick day, doubled tally, same night-choice rule;
- trip days: the tally counts up all trip (global frozen);
  arrival settles it against the Convergence countdown.

## 10. Economy and out-of-scope (unchanged)

Convergence clock, per-day ration burn at sleep, faint rules,
victory loot/gold, gear wear, the voyage board + merchant shop +
NEED preview, saves. None of that moves.

## 11. Build order

1. DONE — tick clock + marker march + arrival camp (SLEEP only) +
   forced rough sleep. No menus beyond SLEEP.
2. DONE — morning menu: HUNT (+6 ticks, +3 progress, forage with
   jackpot) / STUDY (+4 ticks, shortcut) / SLEEP (1 quiet tick) /
   MARCH (or B). Tested via the `morning` verifier mode; full
   `validate` gate green. (Later reworked: chrome buttons in §4,
   mid-leg nightfall fizzle replaced by the night choice; morning
   actions past dusk still sleep rough. SLEEP later replaced by
   the RAID arena detour; see §3.)
3. DONE — per-marker quartermasters (see §4). Tested via the
   `merchant` verifier mode; full `validate` gate green.
4. DONE — the §1–§2 redesign: dots ARE camps (one dot per
   marker, hero lands exactly); 24h Time: HH:00 clock; trip DAYS
   counts up and settles at arrival; night PRESS-ON/MAKE-CAMP
   choice; arrival + wake texts. Verifier modes: `night`
   (choice/press/camp/wrap-dawn), arrival/wake text asserts,
   trip-days settle; all day asserts reworked (global frozen
   mid-trip). Full `validate` gate green.
5. Verifier rewrite is ongoing per step (§9 + `morning`,
   `merchant` and `night` modes); the
   full gate (`validate`: memmap, lint, test-harness, test,
   verify-oam, stack-budget, verify-music, verify-walkthrough)
   passes on every step.
6. DONE — merchant/shop split (§4.1): the signpost board is an
   overview only (strip preview + marker dots, forecast, NEED,
   GO/LEAVE), and each roadside merchant opens the full supply
   shop (PROV + all gear slots + LEAVE). Forecast stays
   deterministic per (scene, route, day); weather taxes stay in
   the burn rate and the NEED preview.

## 12. Open questions

- Hunt/study/boot numbers (§3 is a first guess).
- Whether any current pool event depends on flavour/ambient
  staging and needs reweighting once ambient is gone.

(Answered: 24h clock is `Time: HH:00` from the 06:00 dawn;
merchant placement is route-authored `camps` data —
shipped routes trade every 5th camp, act-1 mid-trip.)
