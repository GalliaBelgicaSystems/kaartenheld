# Journeys — travel-demo road content

Data for the travel-demo ROM's journey system (`kaartenheld-travel-demo.gb`).
Compiled by `tools/screen_compiler/journey_compile.py` into
`src/game/travel_content.c` (ROM bank 14); `make journeys` rebuilds it,
`make journeys-check` fails loudly if the committed C is stale, and
`make journeys-selftest` runs the compiler's own negative tests
(unknown weather keys, stale duration keys, bad or empty `only_in`
lists, zero-weight pool entries, gated events on climateless roads,
pools with no admissible event or battle, and dead-content warnings
for events gated to weathers a road never rolls).
Never hand-edit the generated C — edit the JSON here instead.

## Routes (`routes/*.json`)

The demo loop is field → town → desolate field → field, all act 2:
`field_to_village` (10 steps), `town_to_desolate` (16 steps),
`desolate_to_field` (10 steps), plus the act-1 variant
`field_to_village_act1` (8 steps, walked while chapter 1).
Town and desolate signposts start their legs; each map also has a
supply merchant (one ANY-map event row covers all three, since every
route prices supplies identically).

A route is one road the signposts can start: `id`, display `name`,
`start` and `destination` scenes (keys of `levels/registry.json`),
`dest_x`/`dest_y` arrival tile, and `act` (1–9, the act the road
belongs to).
Each route carries its own economy and tuning, so the same road can
behave differently per act, and different roads draw different events:

- `supply`: `provisions_price` (merchant gold cost PER PROVISION —
  the shop's `<qty>` selector locks a quantity, one press buys the
  whole lot; each map's merchant stocks its
  outgoing road's list price, with an ANY-map fallback row keeping
  the old field-road pricing for any merchant map without its
  own row) plus
  `provisions_per_day` (provisions burned per travel day —
  a desert route just eats more) plus
  `gear_tier` (1..3: which material tier this road's merchant
  stocks per slot -- field 1, town 2, desolate 3; lanterns clamp
  to their 2-tier max).  The shop also sells buy-once
  road gear out of GameState in those material tiers, replacing the
  old kit at full durability on every purchase.
  All tuning (tier names, prices, wear per day, per-tier effects)
  lives in gear/*.json, compiled into per-bank ROM tables; each shop
  row sells this road's tier, the HERO tab shows material + durability
  (`LEATHER 100` = leather at 100%).  Gear wears per burned travel day
  and breaks at 0%; see "Supply shop & forecast strip" below.
- `camp`: legacy daily-camp tuning, still validated; HUNT/REST
  are retired at runtime (docs/new-travel-experiment.md §9) — those
  bodies are dead code — while STUDY is live again behind the camp
  STUDY row (dusk carry / dawn in-place, `study_save/lost/prov`).
  Kept in the schema so old route files
  stay valid; a follow-up may drop the block (and shrink
  TravelRoute) once tooling no longer references it.
  `starve.provisions_every` still matters: consecutive days begun at
  zero provisions faint the hero at that cadence (2 on all routes).
- `methods`: carriage (instant, paid) and/or walk (fixed `steps`,
  now denominated in **days** — one dawn-to-dusk leg each;
  per-step event `frequency`, and a `pool` of `{event, weight}`
  entries; weights sum to at most 255 for the fixed-bank sampler).
- `weather` (optional): the road's ambient climate — one entry per
  weather (`clear` = sun, `rain`, `storm`, `heat` = very hot, `cold`,
  `wind`, `snow`, `fog`) with a roll `weight` (0 = never on this
  road — the desert road runs very hot with no rain nor fog; all
  weights sum to at most 255), a `stay`/`decay` pair of fifths
  (chance out of 5 the condition holds tomorrow, minus `decay`
  per consecutive day held: sunny spells run `stay` 4 `decay` 0,
  so 4/5 every day; rain runs `stay` 4 `decay` 1, so 4/5 then
  3/5 then 2/5 then 1/5, then it must change), extra `provisions`
  burned per day while it holds (rain, fog, and heat all eat
  extra; clear skies are free), and a `hunt` delta added to the
  hunting jackpot chance (clear skies hunt well at +10, storms
  and snow barely at all). Each road tunes its own climate, so
  the same trip runs hotter, colder, or stormier depending on the act:
  act-1 roads stay gentle (light storms, no snow) while act-2 roads
  roll real heat, cold snaps, and snow. Snow halves the daylight
  budget (8 -> 4 micro-steps) and doubles the dusk-camp burn.

 ## Day/night legs (docs/new-travel-experiment.md)

 Each trip day is one dawn-to-dusk leg: dawn rolls the weather and
 grants a daylight budget (8 micro-steps, 4 in snow); every
 micro-step (auto-march or B -- identical cost) burns one. Boots
 shave micro-steps off the leg (cloth 6->5, rubber 6->4, leather
 6->3); event detours (`delay`) and shortcuts (`save`) price in
 micro-steps too, while the `days` field (and battle
 `victory_days`) still burns whole Convergence days. A choice should
 not mix micro-step and full-day costs unless the fiction earns it
 (compiler warning, not an error).

 Daylight 0 mid-leg holds the march on a NIGHTFALL choice: MAKE
 CAMP sleeps rough on the spot (half heal rounded down, unlit
 ambush risk, day burns, next dawn) or MARCH ON keeps marching
 slow (32f cadence) with no new road events except small night
 ambushes (~5%/step, halved with a lit lantern). Every leg ends
 in the dusk camp menu:

 - SLEEP ends the day (Convergence clock +1, day's rations burned,
   next dawn): safe sleep (arrived by day) heals full with the
   quartermaster open; rough sleep (arrived after dark) heals half
   (rounded down), closes the shop, and unlit camps may ambush.
 - PROV buys provisions at the route price (closed at night).
 - STUDY MAP scouts the next leg for a shortcut (pays the route's
   `study_prov`, shortcut shrinks the leg, getting lost grows it,
   lit lantern cushions the detour; latched to the next dawn at
   dusk, applied in place at dawn).
 - Trips open on a dawn camp (STUDY/PROV, no SLEEP row): B/START
   marches out.

 White checkpoint dots are pure progress marks now (no menu); the
 forecast-strip math, NEED preview, and Convergence clock are
 untouched (burns happen at SLEEP, never per micro-step).
- `weather_max_shifts` (optional, default 1): how many times the
  weather may change in one trip. With 1 a trip holds at most two
  conditions — rainy then sunny, say, but never sunny rainy sunny
  again (0 locks the first roll for the whole trip).

Weather is a journey condition, not just another encounter: each
travel day rolls (or keeps) one condition on the travel stream, the
route line shows it (`FIELD ROAD STORM`), and it changes what the
road costs. Clear skies are free; rain, storm, heat, cold, wind,
and fog all eat an extra provision a day, and snow taxes most (+2).
Five crossings keep a weather eye open (see `wx` below),
so rain on the river or fog on the shortcut genuinely hurts.
Weather-gated events (see `only_in` below) only stage under their
listed conditions, so every weather gets encounters that make sense
for it: a fog bank in the fog, a muddy slog in the rain, a shimmering
mirage in the heat. Once a trip's single change is used, the second
condition holds for the rest of the march (even a decayed storm
cannot change again) — at most two weathers per trip, never three.

## Events (`events/*.json`)

Three kinds:

- `battle`: an ambush with fixed stats (`battle` id, `enemy_name`,
  `enemy_hp`, `victory_gold`, `victory_days`, `victory_provisions`
  (provisions granted on victory), buffed `late_enemy_hp`
  once the Convergence clock hits zero).
- `choice`: a prompt with two options (`opt1`/`opt2`, at most 8 chars
  each). Each option either stages a fight (`battle`: a battle-event
  id) or applies numeric effects (`gold`, `food`, `water`, `heal`,
  `hurt`, `delay` added steps, `save` shaved steps, `days` extra
  burned days). Resources floor at zero, heals cap at max, and any
  death is a cold hard game over.
- `ruins`: the roadside-ruins detour (explore loads the ruins map,
  ignore keeps the schedule).
- `ambient`: one flavor line (`text` only, `[A]`-dismissed, no
  options, no risk rolls, no costs, no rewards). Pinned once per leg
  by the runtime on an open-road micro-step that rolled no real
  event (drawn without replacement per trip, never at night, never
  on checkpoints or camp). `acts` + `only_in` gate it exactly like
  other events; the compiler validates it the same way, and rejects
  ambient ids in any route pool (they are pinned, never pooled).

Every scenario gives success and failure the same odds: each option
carries `risk: 50`, and the compiler rejects anything else.
Each option also carries a `fail` branch (own result line plus
override effects, or its own `battle`) that applies when the roll
fails, so every choice can go either way.
`acts` lists the acts an event may appear on (default: all); the
compiler fails loudly if a route pools an event that does not admit
the road's act, or stages a battle that does not admit it either.
`only_in` lists the weathers an event may stage in (default: any);
gated events are filtered out of the pool while another condition
holds, and the compiler fails loudly if a road's pool ends up with
no admissible event for one of its allowed weathers. Gate sparingly
and keep universals in every pool: `storm_shelter` needs rain or
storm, `strange_fog` needs fog, `landslide` needs rain or storm,
`wild_berries` need clear skies or heat, `muddy_trail` needs rain
or storm, `heat_haze` needs heat.
Delay/save are denominated in micro-steps (a landslide costs dusk,
not a Convergence day); `days` burns whole days. One choice should
not mix the two unless the fiction earns it (compiler warning).

An option may also carry `wx`: a per-weather delta table keyed by
weather name (`rain`, `storm`, `fog`, ...) with `hurt`/`delay`/
`save`/`days`/`provisions` overrides (−10..10) that apply while
that weather holds — rain and storm sharpen a ford or a climb
(+hurt), fog eats a shortcut's saving (−save) or stretches a wrong
turn (+delay). Battle options only sharpen `hurt`. The deltas bake
into the staged event (both branches), so the outcome lines already
show the weather-sharpened numbers. A lantern in the pack cancels
the fog navigation extras (delay/save only — a mixed fog delta still
applies in full, so no penalty is ever silently dropped) and keeps
a lit lantern cancels fog navigation extras (delay/save only).
Unlit rough camps roll a 1/5 night ambush; lit camps never do.

## Voyage board & forecast strip

Each map's signpost opens the voyage board at once (no descriptive
text first): a `DESTINATION:` header naming the road, a `GOLD` row, one row per voyage method
(`CARRIAGE` instant, `WALK` slog -- carriage stays a peer row, never
a toggle), a forecast detail block, inline provisions/gear stocking,
a `LEAVE` row, and a message line (`BOUGHT!` / `NEED GOLD!` /
`NEED PROV!` / `OWNED!` / `FULL!`).  The detail block previews the
highlighted voyage before committing: `DAYS` (boots-shaved steps),
dynamic `NEED ~N` provisions (first 4 days burn the peeked forecast,
snow burning double, the rest the likeliest weather; gear-aware so
kit visibly lowers it, camp/detour/loot effects stay out by design),
`HAVE`, first-day `BURN`, the 4-day `NEXT` forecast as journey chrome
icons (sun/rain, same two-icon map as the travel screen's strip),
and `DANGER` (`NONE`/`CALM`/`ROUGH` from the method frequency --
never event names).  The forecast is exact, not an estimate: GO
continues the board's weather stream, so the marched days match the
previewed icons one by one.  It also stays put while you linger:
reopening the board replays the identical forecast until the hero
moves to another map or a day burns (the preview seed mixes origin
map, route, and the Convergence day counter; opening the board draws
no RNG itself).  `GO` on a voyage row starts it (the board blocks
poor carriages with `NEED GOLD!` and under-provisioned walks with
`NEED PROV!`); `B`/`LEAVE` backs out unmoved.  The merchant NPC only
explains the road (ask the signpost, walk needs prov, rain/heat eat
more, hunt low, rest heals, gear helps) instead of selling.

The provisions row carries a `<qty>` lock-in selector
(LEFT/RIGHT sizes it, A buys the whole quantity at once); the gear
rows sell this road's fixed tier (A buys it at full durability,
replacing whatever is worn; all numbers come from gear/*.json). A
row shows the tier price (`80G`), `FIX` to re-buy a matching worn
tier (half price at/above half durability, full price below), or
`MAX` when topped here or holding a better tier from down the road;
`OWNED!` fires on a `MAX` row. The quantity never
exceeds what the purse covers or what fits under
the 99-stock cap, and a full stockroom refuses with `FULL!` instead
of charging for rations you never receive.

Gear wears only while travelling: every burned travel day costs
durability by the tier's wear rate (see gear/*.json), floored at 0.
At 0% the item breaks: tier and ownership clear and the arrival
popup names every broken slot (`YOUR BOOTS BROKE!`), so the next
board visit re-buys rather than FIXes.  A broken slot grants
nothing: no step shave, full rain/fog taxes, no hunt softening,
no navigation cancel, no rest protection. The HERO tab lists each
slot as material + durability (`LEATHER 100` = leather at 100%; the
names come from gear/*.json, shared with the shop and logic tables).

The journey screen's last two rows are the forecast strip: row 16
holds the pointer tile fixed under today (col 15), row 17 the 5-day
window (today, then the next four peeked weathers —
`g_travel_wx_future`, rolled from a dedicated weather stream so
camp rolls and event picks can never reshuffle it). The icons scroll
left each step and fall off the left edge while fresh forecast enters
from the right; slots past the goal stay blank. Only sun and rain
icons exist on the sheet, so fog/snow/wind all render as rain for now.

## Event list

### People & encounters

- `stranded_merchant`: Share provisions with a stranded merchant for gold, or leave them hungry.
- `route_info`: Listen to a traveller's news for a shortcut, or walk on past.
- `wounded_adventurer`: Aid a hurt fighter for a share of their loot, or leave them behind.
- `lost_child`: Guide a lost child home for a detour, or leave the child behind.
- `pilgrims`: Wait a day for a pilgrim procession, or shove rudely through it.
- `supply_merchant`: Buy provisions from a travelling merchant, or decline the goods.
- `former_enemy`: Greet an old foe and collect an old debt, or avoid the meeting.
- `join_journey`: Accept a fellow walker's shared meal and slower pace, or decline the company.
- `traveler_help`: Share supplies with a traveller for gold and a detour, or walk on past.

### Road & environment

- `landslide`: Climb a fresh landslide and get hurt, or detour around it.
- `muddy_trail`: Slog a rain-muddied trail for a delay, or wait it out (rain/storm only).
- `heat_haze`: Push through shimmering heat and get hurt, or rest in the shade (heat only).
- `abandoned_camp`: Search a deserted camp for leftover food and gold, or leave it alone.
- `dangerous_shortcut`: Take a thorny shortcut for a big saving at a bloody cost, or stay safe.
- `river_crossing`: Ford a fast river and get hurt, or pay a bridge toll instead.
- `storm_shelter`: Shelter from a storm for a day, or push on and get battered.
- `wrong_sign`: Follow a sign that looks wrong and lose time, or ignore it and walk on.
- `strange_fog`: Wait out a thick fog, or push through and get lost and hurt.
- `old_shrine`: Rest at an old shrine for a blessed heal, or pass by untouched.

### Supplies & resources

- `spoiled_food`: Throw out spoiled provisions, or risk eating them and fall ill.
- `water_source`: Take found provisions (plus healing), or haul a bigger load instead.
- `depot_parts`: Strip an abandoned depot for sellable scrap, or leave it alone.
- `pack_breaks`: Spend a day mending a torn pack, or dump supplies to lighten the load.
- `trade_food_parts`: Trade provisions for scrap with a tinker, or decline the deal.
- `wild_berries`: Pick wild berries for the road, or leave the bushes alone.
- `cook_meal`: Buy a hot meal that heals, or decline and keep your gold.
- `supply_cache`: Dig up a buried supply cache for provisions, or leave it buried.

### Combat & danger

- `ambush_slimes`: Slimes burst from the roadside and must be fought off.
- `slime_trio`: Staged battle row only — a slime trio ambush with victory gold.
- `passage_guard`: Fight the beast blocking the pass, or detour a long way around it.
- `night_stalker`: Stand watch through a fearful night, or sleep and wake up bitten.
- `occupied_camp`: Fight the monsters holding a campsite, or sneak quietly past them.
- `wounded_monster`: Finish a hurt beast for its bounty, or give it a wide berth.
- `battle_signs`: Search a recent battlefield for loot, or hurry on and save a step.
- `powerful_enemy`: Fight a slime pack for a rich reward, or flee and lose time instead.
- `skirmish_bats`: Staged battle row only — a bat ambush with victory gold.
- `skirmish_spiders`: Staged battle row only — a spider ambush with victory gold.
- `weak_beast`: Staged battle row only — a wounded beast that pays a small bounty.

### Mysteries & worldbuilding

- `slime_tree`: Scrape valuable goo off a slime-covered tree, or leave it alone.
- `waystone`: Touch a flickering Waystone for warmth, or leave its magic alone.
- `abandoned_village`: Search evacuated houses for supplies at the cost of a detour, or pass by.
- `slime_letter`: Read a dropped letter mentioning the Lord of Slimes, or leave it lying.
- `convergence_talk`: Hear a traveller's warning about the Convergence, or walk on past.
- `watched`: Call out to eyes watching from a ridge, or hurry on and save a step.
- `ruined_monument`: Read an ancient monument's account, or leave its story unread.
- `strange_animals`: Follow strangely behaving animals to a berry trail, or avoid them.
- `strange_light`: Investigate a cold fire on the horizon for its cache, or make an early camp.

### Choices with consequences

- `repair_cart`: Spend two days repairing a stranger's cart for later-paid gold, or leave it.
- `strange_noises`: Check ominous noises in the dark and fight what you find, or ignore them.
- `share_food`: Share provisions with a hungry family for their gratitude, or refuse them.
- `help_settlement`: Spend two days helping a village for provisions and gold, or pass by.
- `distress_signal`: Answer a signal fire for a delayed reward, or ignore it and keep the pace.
- `protect_caravan`: Guard a caravan against slimes, or decline the work.
- `ruins_sight`: Spot old ruins off the road and choose to explore or ignore them.
