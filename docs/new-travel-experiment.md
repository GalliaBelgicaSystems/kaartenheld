# Travel ticks — 24h cycle plan

Status: PLAN (Dec 2026). This replaces the previous day/night-legs
design completely. The legs/daylight/dawn-camp/study-carry/nightfall-
choice/ambient implementation lives on branch `experiment-new-travel`
and is abandoned; nothing is salvaged except the event pool data and
the voyage board. This doc is the new build record.

## 1. Goal

A trip is a chain of step markers. Each 24h cycle is a fixed number
of **ticks**; reaching the next marker costs a fixed number of ticks.
Some days you reach the marker before nightfall and sleep safe. Some
days delays eat your ticks, night catches you on the road, and you
sleep outside. No flavour text, no scouting minigames, no choices
about the night — just walking, random encounters, and the clock.

## 2. Core loop

```text
DAWN:   morning menu (HUNT / STUDY / SLEEP / MARCH). The next
        marker's distance is rolled (random per leg, §3).
MARCH:  auto-march or B, 1 tick per micro-step, toward the marker.
MARKER: reached by day -> camp menu (SLEEP, + PROV if a
        quartermaster is here) -> sleep -> next dawn.
NIGHT:  clock passes the day ticks mid-leg -> forced rough sleep
        on the spot -> next dawn (same morning menu, same marker
        still ahead with its remaining ticks).
```

One micro-step always costs exactly 1 tick, auto or B (B keeps its
identical-cost rule). Event delays/detours cost extra ticks; that is
the entire reason anyone ever sleeps outside. The hero sprite
strides 1px per burned tick (auto or B alike), so he visibly walks
the strip between camps instead of teleporting.

## 3. Numbers (starting tuning, retune by playtesting)

| Thing | Ticks |
|---|---|
| 24h cycle | 24 total: **16 day + 8 night** |
| Marker distance | **random per leg**, rolled at dawn from the
  route range (shipped routes: 5–12 ticks) |
| Snow day | day portion **8** instead of 16 |
| Boots shave | the existing proportional shift tables apply to
  the roll (better boots shave more; bare/worn feet shave
  nothing); result floored at 3 |
| HUNT | spends 6, advances 3, yields provisions, eats 1 |
| STUDY | spends 4, may shortcut the remaining distance |
| Morning SLEEP | spends 1, nothing else (placeholder) |

A short marker (≤ day ticks left) usually finishes by day;
delays eat the slack and push arrival past tick 16 into a forced
sleep-out. A long marker (> day ticks) guarantees at least one
rough night outdoors mid-leg — multi-day treks to one camp. Boots
shave the rolled distance through the existing shift tables (kept
data-driven, not hardcoded); snow halves the day portion, so the
same marker that was safe in clear weather strands you in the snow.

## 4. Menus

### Arrival camp (marker reached by day)

- **SLEEP** — safe sleep: full heal, burn the day's rations at
  today's rate, Convergence clock +1, next dawn.
- **PROV** — quartermaster quantity buy at the route price, but
  **only if this marker has one**. Merchant presence is per-marker
  route data: some camps are trading posts, some are just a fire
  and bedrolls (SLEEP only). Closed at night is moot — arrival
  camps only happen by day.

### Morning (every dawn, safe or rough)

HUNT / STUDY / SLEEP / MARCH as chrome tile buttons (left to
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
- **SLEEP** — kept for now though it makes little sense in the
  morning: rest 1 tick, nothing else.
- **MARCH** — resume walking (B anywhere is the same: one
  micro-step, one tick, identical cost as always).

## 5. Night and rough sleep (forced, no choice)

The moment a march tick lands past the day portion (tick 16, or 8
on snow days) without reaching a marker, the march stops and the
hero sleeps outside on the spot. Same rules as the old rough camp,
kept as-is:

- half heal, rounded down;
- unlit camps roll the night ambush (1/5; lit lanterns never do);
- the day burns (rations at today's rate, Convergence +1);
- next dawn shows the morning menu; the marker is still ahead.

There is no MARCH ON, no prompt, no slow night marching. Night is
something that happens to you, not a phase you play.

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
- marker by day: 8 clean ticks reach camp, SLEEP burns the day;
- forced rough: delays past tick 16 sleep outside (half heal,
  unlit ambush risk), dawn resumes toward the same marker;
- morning menu: hunt (ticks pass, small progress, net food),
  study (ticks pass, shortcut shrinks distance), sleep (1 tick),
  march resumes;
- merchant sometimes: PROV present/absent per marker data
  (trader camps: cursor/quantity/bulk-buy/poor/full/sleep-then-dawn;
  plain camps stay SLEEP-only);
- events: ambush / ruins / merchant stage from the pool, delays
  cost ticks, no flavour lines anywhere (grep the suite);
- snow: 8-tick day, doubled burn, same forced-sleep rule.

## 10. Economy and out-of-scope (unchanged)

Convergence clock, per-day ration burn at sleep, faint rules,
victory loot/gold, gear wear, the voyage board + supply shop +
NEED preview, saves. None of that moves.

## 11. Build order

1. DONE — tick clock + marker march + arrival camp (SLEEP only) +
   forced rough sleep. No menus beyond SLEEP.
2. DONE — morning menu: HUNT (+6 ticks, +3 progress, forage with
   jackpot) / STUDY (+4 ticks, shortcut) / SLEEP (1 quiet tick) /
   MARCH (or B). Ticks past the day portion fizzle into a forced
   rough sleep. Tested via the `morning` verifier mode; full
   `validate` gate green.
3. DONE — per-marker quartermasters: route JSON `camps` lists
   trader camp indices (compiled into the `camp_merchants` bitmask,
   last field of TravelRoute so no offset moves); trader camps gain
   the PROV row (LEFT/RIGHT quantity, A bulk-buys at the route
   price reusing the board's bank-16 buy body, BOUGHT!/NEED
   GOLD!/FULL! feedback), plain camps stay SLEEP-only. Camp input
   runs bank-side (TRAVEL_CAMPUI_*) to protect the fixed-bank
   budget. Every 5th camp trades (route-authored lists, §12
   answered: explicit per-route data, not a pattern rule).
   Tested via the `merchant` verifier mode; full `validate` gate
   green.
4. (N/A — this branch starts before the old branch's files; there
   is no ambient/study-carry/nightfall-choice/daylight code here.)
5. Verifier rewrite is ongoing per step (§9 + `morning` and
   `merchant` modes); the
   full gate (`validate`: memmap, lint, test-harness, test,
   verify-oam, stack-budget, verify-music, verify-walkthrough)
   passes on every step.

## 12. Open questions

- Hunt/study/boot numbers (§3 is a first guess).
- Clock display format (row layout, icons).
- Whether any current pool event depends on flavour/ambient
  staging and needs reweighting once ambient is gone.

(Answered: merchant placement is route-authored `camps` data —
shipped routes trade every 5th camp, act-1 mid-trip.)
