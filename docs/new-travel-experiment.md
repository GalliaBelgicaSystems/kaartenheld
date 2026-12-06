# New Travel Experiment — Day/Night Legs Implementation Plan

Status: IMPLEMENTED (Dec 2026). ROM, compiler, content, and verifier
changes all landed; `tools/verify_travel_demo.py` covers every new
behavior (nightfall, campshop, ambient, daylength, dawn camp, study)
and the migrated old flows. Open questions (§14) resolved as: flat route price closed
at night; safe sleep full heal / rough half (rounded down); night
ambush ~5%/step unlit, halved lit; snow halves daylight AND keeps
the doubled burn; B costs identical daylight; ~10 ambient lines, most
universal with a few weather-gated; white dots kept as progress dots
(plus pinned-event slots display). Known follow-ups: TravelRoute
still carries the retired hunt/rest camp tuning (validated but
unread — drop it in a layout-touching change; study tuning is live
again behind the STUDY row); the ruins
chest/LEAVE-RUINS content is scoped to MAP_ACT2_RUINS while entry
lands in DUNGEON_EAGLE_ROOM_1 (17-room dungeon commit predates this
experiment — needs a content re-scope, out of scope here); travel-demo
telemetry event ids (DAY_STARTED/NIGHTFALL/CAMP_SAFE/CAMP_ROUGH/
AMBIENT_SHOWN) are defined append-only in telemetry.h but the
travel-demo ROM builds telemetry out, so WRAM (`g_travel_*`) is the
inspect path there. Original plan below — kept as the build record.

## 0. Locked decisions (from review)

- A 10-day trip should take roughly **3–5 minutes** (~20–30 s per day).
- **B keeps working exactly like today**: instant micro-step advance,
  dismiss/confirm at menus, continue past checkpoints. No new costs,
  no forced-march penalty, no behavior to relearn.
- **Day/night cycle with a daylight budget.** Reach camp before
  nightfall → sleep safely. Caught out after dark → sleep outside
  (rough) and risk monsters. **Marching through the night is allowed.**
- **Camp menu is SLEEP/STUDY/PROV at dusk, STUDY/PROV at dawn.**
  Nightfall mid-leg offers MAKE CAMP (sleep rough on the spot) or
  MARCH ON (see §5 follow-up, Dec 2026).
- **Event delays are a mix**: small time costs in daylight/micro-steps,
  rare heavy ordeals in full Convergence days.
- **Ambient flavor fills the gaps** between signature events.

## 1. Goal and non-goals

Goal: no one finishes a trip by spamming B through empty days. Every
leg shows something new, every dusk forces one real decision, and
the 3–5 minute trip feels like a journey instead of a loading screen.

Non-goals:

- The day-denominated economy does NOT change: burn rates,
  Convergence clock, NEED math, faint rules, victory/loot, saves.
- The forecast board does NOT change shape (it already shows days,
  NEED, burn rate, DANGER, 4-day icons).
- No new art commissions: reuse journey chrome + font text.
- No save-format changes: all new state stays transient WRAM.

## 2. Core loop (one day)

```text
DAWN:   roll weather, shift forecast strip, "DAY N" banner
MARCH:  auto-march (~16-24f per micro-step) or B for an instant
        micro-step, exactly like today, just more steps per day
        1 signature road event per leg + 1-2 ambient flavor lines
DUSK:   track ends at the camp marker -> camp menu (mandatory stop)
NIGHT:  resolve sleep (safe or rough), tick the clock -> next dawn
```

A 5-day trip is 5 runs of the track. Spamming B still moves fast,
but it can no longer *skip* anything: every leg ends in a camp menu
and nearly every leg interrupts the march at least once. Trip time
becomes reading-and-deciding time (~25 s/leg), not walking time.

## 3. Daylight model

Each dawn grants a daylight budget in micro-steps. Suggested tuning:

- Leg length: 6 micro-steps. Daylight budget: 8.
- Every micro-step (auto OR B — identical cost, per the B constraint)
  burns 1 daylight.
- Snow days: budget halved (8 -> 4) AND the day's burn stays doubled
  (existing snow rule, unchanged).
- Boots shave micro-steps off the leg (cloth 6->5, rubber 6->4,
  leather 6->3ish — retune from the current step-shave table).

Consequences:

- A clean leg always arrives by day (6 <= 8): no penalty for
  marching straight through, spammer or not.
- Night is caused, never random: event detour delays (+micro-steps),
  mosquito slow (existing), snow. The player can always see it coming
  on the daylight meter (see §7).
- If daylight hits 0 mid-leg: NIGHTFALL banner + telemetry; marching
  continues under night rules (§4).

Deliberately NOT modeled: hurrying costs, waiting costs, time-of-day
effects inside events. Keep the clock to one number.

## 4. Night rules (marching through the night is allowed)

While night holds (daylight exhausted, camp not yet reached):

- March cadence drops to the slow rate (32f, same constant as the
  mosquito slowdown — reuse, don't retune).
- No new road events stage (too dark to see them coming). The one
  exception: night ambushes. Each night micro-step rolls a small
  ambush chance (~5%, tunable): unlit travelers fight slimes/bats
  from the existing battle pool; a lit lantern halves it (the
  lantern becomes the night gear, mirroring its rest protection).
- Weather keeps burning normally (rain at night still taxes).

Reaching camp at night forces the rough branch of §5. There is no
way to "wait out" the night on the road — marching on is always
allowed, camping rough is always available.

## 5. Camp menu: SLEEP/STUDY/PROV (dusk), STUDY/PROV (dawn)

Dusk camp (track end) opens a menu with three rows (SLEEP / PROV / STUDY MAP):

- **SLEEP** — ends the day, advances the Convergence clock by 1,
  burns the day's rations (the existing per-day rate + weather tax,
  unchanged), then next dawn.
  - Arrived by day (daylight left): **safe sleep** — full heal,
    lit-or-not never ambushed, quartermaster open.
  - Arrived at/after nightfall (daylight 0): **rough sleep** —
    half heal (rounded down), unlit camps roll the night ambush
    (same 1/5 as today's unlit rests), and the quartermaster is
    closed (goes home at dark — this is the real price of arriving
    late, and it teaches itself).
- **PROV <qty>** — camp quartermaster, same lock-in selector and
  all-or-nothing rules as the voyage board, priced at the route's
  `provisions_price` (no markup by day; night closure is the whole
  incentive). Buying never ends the day; SLEEP (or START) does.
  Cap 99, FULL! instead of overcharging — identical semantics.
- **STUDY MAP** — scouts tomorrow's leg for a shortcut: pays the
  route's `study_prov` up front (floored at zero, never a day burn),
  then rolls shortcut (`study_save_min/max`, shrinks the next leg)
  vs getting lost (`study_lost_min/max`, grows it). A lit lantern
  cushions the lost steps. At dusk the result latches as a carry
  applied to the next dawn; at dawn it reshapes today's leg in
  place (dawn camps offer STUDY/PROV with no SLEEP row — the trip
  starts there, so there is nothing to sleep through; B/START
  marches out).

Deliberate removals (see §9): HUNT/REST leave the camp menu.
STUDY is back (Dec 2026 follow-up): the retired `camp.study`
tuning (`save/lost/prov`) prices it again, no new content fields.
Foraging pressure moves to the NEED preview (stock before you go)
plus mid-leg events that grant provisions. If playtesting shows
starvation spikes, the first knob is hunt-yield tuning, not
re-adding camp hunt.

## 5.1 Nightfall choice (Dec 2026 follow-up)

Daylight 0 mid-leg no longer marches on silently: the march holds
on a NIGHTFALL choice — **MAKE CAMP** sleeps rough on the spot
(same rough rules as a night camp: half heal rounded down, unlit
ambush risk, day burns, next dawn), **MARCH ON** keeps marching
slow through the dark (no new road events except ~5%/step night
ambushes, halved lit). B confirms like A here. The old
"forced rough camp at the track end" is unchanged for legs that
reach camp after dark.

## 6. Event delays: a mix, with a rule

Existing effect fields stay valid; only their denomination gets a
rule:

- **Daylight/micro-step costs** (the common case): `delay`, `save`,
  `prov`, `hurt`, `heal`, small `gold`. A landslide costs you dusk,
  not a Convergence day. A shortcut saves micro-steps (arrive
  earlier, safer). The NEED forecast already excludes these, which
  stays correct.
- **Full-day burns** (the rare heavy case): the `days` field,
  `victory_days`, dungeon-scale detours. A storm that forces camp
  for a day, a relic room that costs a day — these keep burning the
  Convergence clock exactly as today, and NEED keeps excluding them.

Convention (enforced by review + a compiler warning, not a hard
error): a single choice should not mix micro-step delays with a
`days` burn unless the fiction earns it (e.g., "lose the trail AND
lose the day"). When in doubt, price in daylight.

## 7. Ambient flavor (gap filler, not content)

New event kind `AMBIENT` alongside BATTLE/CHOICE/RUINS:

- One text line (+ optional second line), `[A]`-dismissed, no
  options, no risk rolls, no costs, no rewards (or a trivial +1 prov
  berry bush at most — keep it free of economy).
- Same gating as other events: `acts` + `only_in` weather lists,
  validated by `journey_compile.py` the same way.
- Scheduling: 1 ambient pinned per leg, drawn without replacement
  per trip from a small per-act table (~10 lines is plenty to start),
  staged on an open-road micro-step that rolled no real event.
  Never interrupts checkpoints, camp, or night.
- Purpose is texture, not systems: weather narration ("Heat shimmers
  off the trail."), omens ("Old boot-prints, heading east."), world
  hooks (Convergence dread, slime signs).

Writing the initial ambient tables is content work (a few dozen
lines), deliberately sized so it never blocks the systems build.

## 8. Worked example (5-day FIELD ROAD, no gear)

Route: 5 days, 3 prov/day, clear-biased climate, 6 micro-steps/leg,
8 daylight budget.

- Day 1 (CLEAR): march 6, no event, camp by day. SLEEP. Burn 3.
  NEED preview said ~15 + mode days; on track.
- Day 2 (RAIN): march, river-crossing event (ford: +1 step, or pay
  bridge toll). Camp by day, barely. SLEEP. Burn 4.
- Day 3 (STORM): march, landslide detour (+2 steps) pushes past
  dusk. NIGHTFALL on step 7. March on in the dark (slow), one night
  ambush (win), reach camp. Rough SLEEP (half heal, quartermaster
  closed). Burn 4 + 0 extra days (delays were daylight, not days).
- Day 4 (CLEAR): ambient line ("A slime watches from a stump."),
  camp by day. BUY 10 prov, SLEEP. Burn 3.
- Day 5 (WIND): march, arrive. Total: 5 Convergence days, same as
  the old 5-step trip's clock cost, but ~2 minutes of actual play
  instead of ~20 seconds of mashing.

## 9. Migration (what happens to the old systems)

- **White checkpoints** become pure progress dots + pinned-event
  slots (no menu). The checkpoint menu (HUNT/REST/STUDY/CONTINUE)
  is deleted; dusk camp replaces it 1:1 as the decision point.
- **Camp bodies** (`travel_camp_banked` hunt/rest branches),
  mosquito slow, lantern rest protection: hunt/rest retire;
  mosquito slow retires with them (night-slow replaces the mechanic,
  lantern keeps its fog + night roles). The old STUDY branch is back
  in service behind the new STUDY menu row (Dec 2026). Remove the
  dead bodies if bank space is needed; otherwise leave dead (flag
  the follow-up).
- **travel_update checkpoints**: replaced by dusk-camp entry +
  night rules. The auto-march core, B-nudge, event staging, faint,
  victory, ruins, and faint/capture paths are untouched.
- **Tests to retire or rewrite**: every camp-* verifier mode (hunt,
  rest, study, mosquito, lantern-rest, camp-fix paths) plus the
  `_stage_checkpoint` / `_camp_goto` helpers; the ruin/ambush/hunt
  flows they cover move to leg/ambient coverage.
- **`g_travel_slow`**: repurpose or retire (it currently means
  mosquito-bitten; night could reuse the same slow path).

## 10. Technical shape

- New transient WRAM (BSS, zero-init per AGENTS.md §52.27):
  `g_travel_daylight` (uint8, remaining budget),
  `g_travel_night` (uint8 flag, set at 0, cleared at dawn).
  ~2 B; re-run `make stack-budget` + the §52.19 sentinels after
  any banked-body placement change.
- New views in the existing journey screen (no new ScreenId):
  `TRAVEL_VIEW_CAMP` (overlay menu like the old checkpoint menu)
  plus the night state. Same `MenuFrame` + diff-skip paint pattern;
  first-entry LCD discipline unchanged.
- New banked bodies behind thin fixed wrappers
  (AGENTS.md §52.11.1): daylight tick, dusk entry, camp resolve,
  night ambush roll, ambient stager. Bank 17 has room; keep all
  fixed-bank additions to staging + single dispatch calls
  (fixed bank is near its ceiling).
- `journey_compile.py`: accept `kind: ambient` (+ schema + the
  existing acts/only_in validation, no new machinery), and emit a
  compiler *warning* (not error) for choices mixing daylight and
  full-day costs.
- Journey content JSON: no route schema changes required. Ambient
  tables are new files under `journeys/events/` with the ambient
  kind (or a dedicated `journeys/ambient/` dir if the compiler
  prefers; keep the loader generic).
- Render: NIGHTFALL banner on the transient message row (no new
  layout). Persistent day/night indicator is P1: options are (a) a
  moon tile next to the new sun tile in the chrome sheet (needs a
  gfx rule + VRAM window check), or (b) a font DAY/NITE tag in the
  status row. Do not block the systems build on it.
- Debug ROM first: all new state rides `g_travel_*` WRAM, so no
  snapshot/descriptor version bumps are expected unless a section
  is added (keep it to existing sections + version notes if so).

## 11. Telemetry & harness contract (non-optional, per AGENTS.md)

- New events (append-only): `DAY_STARTED` (day number),
  `NIGHTFALL` (day number, micro-steps over), `CAMP_SAFE` /
  `CAMP_ROUGH` (day number, which), `AMBIENT_SHOWN` (event id).
- `INSPECT`/snapshot gains: time-of-day (DAY/NIGHT), daylight
  remaining, camp state. No byte-layout promises to scenarios.
- At least one scenario per new behavior: safe camp, rough camp,
  night march + night ambush (lit vs unlit lantern), ambient shown,
  snow-halved budget, shop-closed-at-night.
- The board's NEED/preview assertions stay exactly as they are
  (forecast math is untouched).

## 12. Test plan (host side, `tools/verify_travel_demo.py`)

- New modes: `nightfall` (forced delays push past dusk; assert
  NIGHTFALL + rough camp + closed shop), `campshop` (day-camp buy,
  night-camp refusal), `ambient` (forced ambient pool: shown,
  dismissed, no state change), `daylength` (10-step route takes
  N±X frames, B-spam can't finish under the floor).
- Updated modes: every march loop gets longer tick budgets and step
  counts (4-6 micro-steps/day instead of 1 step/day); camp-* modes
  retire with the bodies they cover; the honest-economy `loop`
  stays valid (slower, same asserts).
- Keep the deterministic seeding: board-open seeds stay put, so
  all of the above stages deterministically under `SET_RNG`-style
  pokes like today.

## 13. Suggested build order

1. Micro-steps + daylight budget + mandatory dusk camp
   (SLEEP/STUDY/PROV; dawn STUDY/PROV), B semantics byte-identical.
   Camp HUNT/REST retired in the same diff (flag tests to update,
   don't leave them red).
2. Night rules: NIGHTFALL choice (MAKE CAMP rough / MARCH ON slow,
   no events except ambushes), lantern relevance, shop closed.
3. Ambient kind + compiler + seed tables + guaranteed daily beat.
4. Observability: telemetry, snapshot fields, scenarios.
5. Persistent day/night indicator (only if the transient banner
   proves insufficient in playtesting).

## 14. Open questions (need answers before Phase 1)

1. Camp shop pricing: route price flat, small markup, or closed at
   night only (recommended: flat by day, closed at night)?
2. Safe sleep heals full HP — too generous, or right for a
   no-game-over road? (Rough: half, rounded down?)
3. Night ambush rate and lantern effect (proposal: ~5%/step
   unlit, halved lit — tune in playtesting)?
4. Snow: halved daylight *and* doubled burn (proposal), or only
   one of the two?
5. Should B cost the same daylight as auto-march (proposal: yes,
   identical), or should hurrying trade daylight for speed?
6. Who writes the first ~30 ambient lines, and do we want them
   per-act from the start or one shared table?
7. Keep the white checkpoint dots as pure progress/event pins,
   or drop the dots entirely in favor of a clean track?
