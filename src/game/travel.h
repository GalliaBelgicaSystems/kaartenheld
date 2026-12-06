#ifndef TRAVEL_H
#define TRAVEL_H

/* Travel-demo journey slice (travel-demo ROM only, TRAVEL_SRCS).
 * Day/night legs over a fixed-day route (docs/new-travel-experiment.md):
 * each dawn grants a daylight budget in micro-steps; every micro-step
 * (auto-march or B, identical cost) burns one.  Open-road micro-steps
 * may roll a pool event (ambush battle or help/ignore choice); delays
 * and shortcuts price in micro-steps, full days burn the Convergence
 * clock.  Each leg ends in the mandatory dusk camp menu (SLEEP ends
 * the day, PROV stocks the quartermaster, closed at night).
 *
 * Engine vs game layer: everything here is game content + game-owned
 * runtime.  The engine only reaches it through the hooks declared in
 * content.h (travel_start from the event executor, travel_update from
 * the journey screen, active/defeat probes from the battle screen).
 * Persistent GameState is untouched: travel state is transient WRAM,
 * so no save format, snapshot, or descriptor changes (the full
 * JourneyState migration is docs/travel-system.md Phase 1-3 work).
 */

#include <stdint.h>
#include <stdbool.h>
#include "screen.h"

#define TRAVEL_POOL_MAX 64
#define TRAVEL_SURPRISE_MAX 32
#define TRAVEL_TEXT_LEN 20
#define TRAVEL_NAME_LEN 11
#define TRAVEL_OPT_LEN 8
#define TRAVEL_METHODS_MAX 2

/* Fixed weather vocabulary (shared by route tables and event
 * interactions; the compiler resolves names to these ids). */
#define TRAVEL_WEATHER_COUNT 8
#define TRAVEL_WEATHER_NONE 0xFF
#define TRAVEL_WEATHER_CLEAR 0
#define TRAVEL_WEATHER_RAIN 1
#define TRAVEL_WEATHER_STORM 2
#define TRAVEL_WEATHER_HEAT 3
#define TRAVEL_WEATHER_COLD 4
#define TRAVEL_WEATHER_WIND 5
#define TRAVEL_WEATHER_SNOW 6
#define TRAVEL_WEATHER_FOG 7

#define TRAVEL_EVENT_BATTLE 1
#define TRAVEL_EVENT_CHOICE 2
#define TRAVEL_EVENT_RUINS 3
#define TRAVEL_EVENT_AMBIENT 4

#define TRAVEL_EVENT_NONE 0xFF
/* Sentinel parked in g_travel_event while a bank-17 ambient line is
 * staged (0xFE is never a real event index: tables cap at 254). */
#define TRAVEL_EVENT_AMBIENT_STAGED 0xFE

/* Journey screen views (travel_paint_banked.c render switch). */
#define TRAVEL_VIEW_CHECKPOINT 0
#define TRAVEL_VIEW_AMBUSH 1
#define TRAVEL_VIEW_HELP 2
#define TRAVEL_VIEW_MSG 3
#define TRAVEL_VIEW_SUPPLY 4
#define TRAVEL_VIEW_RUINS 5
#define TRAVEL_VIEW_MARCHING 6
#define TRAVEL_VIEW_CAMP 7
#define TRAVEL_VIEW_AMBIENT 8
#define TRAVEL_VIEW_NIGHTFALL 9

/* Result message ids (g_travel_msg). */
#define TRAVEL_MSG_NONE 0
#define TRAVEL_MSG_HELPED 1
#define TRAVEL_MSG_IGNORED 2
#define TRAVEL_MSG_WON 3
#define TRAVEL_MSG_HUNTED 5
#define TRAVEL_MSG_RESTED 6
#define TRAVEL_MSG_STUDIED 7
#define TRAVEL_MSG_LOST 8
#define TRAVEL_MSG_HUNT_HURT 9
#define TRAVEL_MSG_REST_SLOW 10
#define TRAVEL_MSG_FAINTED 11
#define TRAVEL_MSG_BROKE 12
#define TRAVEL_MSG_NIGHTFALL 13
#define TRAVEL_MSG_CAMP_SAFE 14
#define TRAVEL_MSG_CAMP_ROUGH 15

/* Faint (the road never kills: 0 provisions for starve_prov_every
 * consecutive turns, or HP hitting zero from any road cause, faints
 * instead of a game over). One shared-RNG byte picks the outcome:
 * <13 safe and sound at the destination (5.1%), <128 robbed of cards
 * at the destination in bad shape (44.9%), <218 back at the origin in
 * bad shape (35.2%), else captured by kobolds at full health with all
 * cards (14.8%). Battle defeat while travelling always captures
 * (never game over). */
#define TRAVEL_FAINT_SAFE_ROLL 13u
#define TRAVEL_FAINT_ROBBED_ROLL 128u
#define TRAVEL_FAINT_ORIGIN_ROLL 218u
#define TRAVEL_FAINT_BAD_HP 5u
#define TRAVEL_FAINT_ROB_COUNT 3u
/* Walking the road with fewer provisions refuses to start (the
 * signpost turns the hero away with a dialogue box). */
#define TRAVEL_MIN_PROVISIONS 5u

/* Pending faint outcome (g_travel_faint, NONE when no faint waits).
 * BSS boots 0 (SAFE), never NONE: only read when
 * g_travel_msg == FAINTED, and travel_clear_state resets to NONE. */
#define TRAVEL_FAINT_NONE 0xFF
#define TRAVEL_FAINT_SAFE 0
#define TRAVEL_FAINT_ROBBED 1
#define TRAVEL_FAINT_ORIGIN 2
#define TRAVEL_FAINT_CAPTURE 3

/* Outcome codes returned by travel_resolve_help_banked() in g_bk_byte_a. */
#define TRAVEL_RES_MSG 0
#define TRAVEL_RES_FAINT 1
#define TRAVEL_RES_ARRIVE 2
#define TRAVEL_RES_BATTLE 3

/* Micro-step outcome codes (travel_step_banked, g_bk_byte_a; forced
 * stage id class in g_bk_byte_b for TRAVEL_STEP_FORCE).  0 needs no
 * fixed action (quiet march, ambient staged inline, or nightfall
 * choice armed -- all with SFX mailbox + repaint handled banked-side). */
#define TRAVEL_STEP_NONE 0
#define TRAVEL_STEP_CAMP 1
#define TRAVEL_STEP_ARRIVE 2
#define TRAVEL_STEP_NIGHT_AMBUSH 3
#define TRAVEL_STEP_POOL 4
#define TRAVEL_STEP_STARVE 5
#define TRAVEL_STEP_FORCE 6
#define TRAVEL_STEP_NIGHTFALL 7
#define TRAVEL_STEP_FORCE_MERCHANT 1
#define TRAVEL_STEP_FORCE_RUINS 2
/* Camp input outcomes (travel_camp_update_banked, g_bk_byte_a). */
#define TRAVEL_CAMPUI_NONE 0
#define TRAVEL_CAMPUI_SLEEP 1
#define TRAVEL_CAMPUI_BUY 2
#define TRAVEL_CAMPUI_STUDY 3
#define TRAVEL_CAMPUI_MARCH 4
/* Outcome codes returned by travel_camp_sleep_banked() in g_bk_byte_b. */
#define TRAVEL_CAMP_RES_MSG 0
#define TRAVEL_CAMP_RES_ARRIVE 1
#define TRAVEL_CAMP_RES_AMBUSH 2
#define TRAVEL_CAMP_RES_FAINT 3

/* Camp menu (g_travel_choice order).  Dusk camp (g_travel_camp == 1):
 * SLEEP ends the day (Convergence +1, rations burned, next dawn);
 * PROV opens the quartermaster quantity buy (closed at night);
 * STUDY scouts tomorrow's leg (shortcut/detour carried to dawn).
 * Dawn camp (g_travel_camp == 2, no SLEEP row): STUDY scouts today's
 * leg in place, PROV buys, B/START marches.  Legacy HUNT/REST ids
 * stay for the retired banked bodies (dead, never staged). */
#define TRAVEL_CAMP_SLEEP 0
#define TRAVEL_CAMP_PROV 1
#define TRAVEL_CAMP_STUDY 2
#define TRAVEL_CAMP_HUNT 0
#define TRAVEL_CAMP_REST 1
/* Nightfall choice (g_travel_choice order while g_travel_nightask). */
#define TRAVEL_NIGHT_MAKECAMP 0
#define TRAVEL_NIGHT_MARCHON 1
/* Dusk vs dawn camp (g_travel_camp). */
#define TRAVEL_CAMP_NONE 0
#define TRAVEL_CAMP_DUSK 1
#define TRAVEL_CAMP_DAWN 2

/* ── Supply-shop travel gear (travel-demo merchant) ──────────────
 * Ownership is one GameState variable bitmask (VARIABLE_ID_TRAVEL_GEAR,
 * the gems pattern: generic storage, so saves cover it with no
 * transport churn).  Each slot ALSO carries a tier + durability:
 * boots in VARIABLE_ID_GEAR_BOOTS, umbrella in
 * VARIABLE_ID_GEAR_UMBRELLA (lo byte tier, hi byte durability
 * 0-100), lantern tier in TRAVEL_GEAR bits 3-4 with durability in the
 * same variable's hi byte (bits 8-15).  Tier 0 + ownership bit is the
 * legacy flat item (full effect, never wears): reachable only via
 * debug staging, never the shop -- the shop always writes tier >= 1
 * with durability 100.  Durability falls per burned travel day (never
 * outside travel).  At 0% the item breaks: wear clears the tier and the
 * ownership bit (the slot reads unowned) and latches a g_travel_broken
 * bit, announced by the broke popup when the trip ends -- so the next
 * merchant visit re-buys rather than FIXes.
 *
 * Tuning (tier names, prices, wear rates, per-tier effect params)
 * lives in the gear JSON files, compiled by tools/screen_compiler/
 * gear_compile.py into gear_tiers_generated.h (counts),
 * gear_shop_generated.h (bank-8 shop), gear_logic_generated.h
 * (bank-11 logic), and gear_names_generated.h (bank-15 HERO names).
 * Nothing here names a tier, price, or wear rate: this header carries
 * only structure (slots, bits, packing). */
#define TRAVEL_GEAR_BOOTS          0x01u
#define TRAVEL_GEAR_UMBRELLA       0x02u
#define TRAVEL_GEAR_LANTERN        0x04u
#define TRAVEL_GEAR_LANTERN_TIER_SHIFT 3u
#define TRAVEL_GEAR_LANTERN_TIER_MASK  0x03u

/* Gear slots (tier/durability accessors take these, never bit ids). */
#define TRAVEL_SLOT_BOOTS    0u
#define TRAVEL_SLOT_UMBRELLA 1u
#define TRAVEL_SLOT_LANTERN  2u

/* Breakage bits (g_travel_broken): slots whose kit wore to 0% and was
 * removed this trip, announced by the broke popup on arrival.  Positions
 * match the ownership bits above, but this is separate WRAM staging
 * (never saved): the popup consumes it on dismiss. */
#define TRAVEL_BROKEN_BOOTS    0x01u
#define TRAVEL_BROKEN_UMBRELLA 0x02u
#define TRAVEL_BROKEN_LANTERN  0x04u

/* Tier 0 = none/legacy (never a table row; tables index tier - 1). */
#define TRAVEL_TIER_NONE 0u

/* Bit layout, single source of truth: boots in VARIABLE_ID_GEAR_BOOTS,
 * umbrella in VARIABLE_ID_GEAR_UMBRELLA (lo byte tier, hi byte
 * durability 0-100); lantern tier in TRAVEL_GEAR bits 3-4 with
 * durability in the same variable's hi byte.  Banks wrap these in
 * tiny helpers (a banked body cannot call across banks, AGENTS.md
 * 52.11.1) but never re-derive a shift or mask.  Macro arguments
 * must be side-effect-free (they may evaluate more than once). */
#define TRAVEL_GEAR_TIEROF(v) ((uint8_t)(((uint8_t)(v)) & 3u))
#define TRAVEL_GEAR_DUROF(v) ((uint8_t)(((uint16_t)(v)) >> 8))
#define TRAVEL_GEAR_PACK(t, d) ((int16_t)(((int16_t)((uint8_t)(t) & 3u)) | ((int16_t)(((uint16_t)(d)) << 8))))
#define TRAVEL_LANTERN_TIEROF(v) ((uint8_t)((((uint8_t)(v)) >> TRAVEL_GEAR_LANTERN_TIER_SHIFT) & TRAVEL_GEAR_LANTERN_TIER_MASK))
#define TRAVEL_LANTERN_KEEPMASK 0xE7u
#define TRAVEL_LANTERN_PACK(keep, t, d) ((int16_t)(((int16_t)((uint8_t)(keep) & TRAVEL_LANTERN_KEEPMASK)) | ((int16_t)((uint8_t)(((uint8_t)(t) & TRAVEL_GEAR_LANTERN_TIER_MASK) << TRAVEL_GEAR_LANTERN_TIER_SHIFT))) | ((int16_t)(((uint16_t)(d)) << 8))))

/* Voyage-plan board rows (g_travel_choice order).  The signpost opens
 * this board; the merchant is explain-only.  Rows 0/1 pick the voyage
 * method (carriage instant, walk slog -- carriage stays a peer row);
 * rows 2..5 stock up inline through the same buy bodies; 6 leaves.
 * The detail block follows g_travel_method (the previewed method),
 * set whenever the cursor sits on a voyage row. */
#define TRAVEL_PLAN_CARRIAGE 0
#define TRAVEL_PLAN_WALK     1
#define TRAVEL_PLAN_PROV     2
#define TRAVEL_PLAN_BOOTS    3
#define TRAVEL_PLAN_UMBRELLA 4
#define TRAVEL_PLAN_LANTERN  5
#define TRAVEL_PLAN_LEAVE    6
#define TRAVEL_PLAN_MAX      6

/* Voyage-shop message (g_travel_shop_msg, row 17 like the main shop). */
#define TRAVEL_SHOP_MSG_NONE    0
#define TRAVEL_SHOP_MSG_BOUGHT  1
#define TRAVEL_SHOP_MSG_POOR    2
#define TRAVEL_SHOP_MSG_OWNED   3
#define TRAVEL_SHOP_MSG_FULL    4
#define TRAVEL_SHOP_MSG_NEEDPROV 5
#define TRAVEL_SHOP_MSG_CLOSED  6

/* Day/night leg tuning (docs/new-travel-experiment.md §3-§4).
 * Each dawn grants TRAVEL_DAYLIGHT micro-steps; snow halves it.
 * Legs run TRAVEL_LEG_LEN micro-steps (boots shave: cloth -1,
 * rubber -2, leather -3). Night marches at the slow cadence;
 * each night micro-step rolls a small ambush (halved lit). */
#define TRAVEL_LEG_LEN 6u
#define TRAVEL_DAYLIGHT 8u
#define TRAVEL_DAYLIGHT_SNOW 4u
#define TRAVEL_NIGHT_AMBUSH_CHANCE 13u
#define TRAVEL_NIGHT_AMBUSH_LIT 6u
#define TRAVEL_CAMP_AMBUSH_CHANCE 20u

/* Auto-march cadence between micro-steps (frames per step) and
 * contextual open-road roll odds (out of 256 per open-road step). */
#define TRAVEL_MARCH_FRAMES 16u
#define TRAVEL_MARCH_SLOW_FRAMES 32u
#define TRAVEL_STARVE_AMBUSH_CHANCE 14u
#define TRAVEL_MERCHANT_LOW_PROV 6
#define TRAVEL_MERCHANT_CHANCE 24u

/* One way to travel a route: paid instant (steps 0, no events) or a
 * slow foot slog. Two pools: pool_* is the MARKER pool (3-6 dots per
 * journey pin one weighted event each); surprise_* + frequency is the
 * rare roadside roll (ambushes + treasure finds only). Fixed-size rows
 * (bank 14, read via banked_copy; no pointers). Costs/steps/pools
 * validated by journey_compile.py. */
typedef struct {
    char name[TRAVEL_NAME_LEN + 1];
    int16_t cost_gold;
    uint8_t steps;     /* 0 = instantaneous, no events */
    uint8_t frequency; /* surprise-roll frequency (per step, vs rng low byte) */
    uint8_t pool_count;     /* marker pool (pinned dots) */
    uint8_t pool_event[TRAVEL_POOL_MAX];
    uint8_t pool_weight[TRAVEL_POOL_MAX];
    uint8_t surprise_count; /* surprise pool (rare rolls) */
    uint8_t surprise_event[TRAVEL_SURPRISE_MAX];
    uint8_t surprise_weight[TRAVEL_SURPRISE_MAX];
} TravelMethod;

typedef struct {
    char name[TRAVEL_TEXT_LEN + 1];
    uint8_t dest_scene;
    uint8_t act;         /* road act (pools admit only matching events) */
    uint8_t dest_x;
    uint8_t dest_y;
    uint8_t provisions_price;  /* gold per provision (supply merchant) */
    uint8_t provisions_per_day;   /* provisions burned per travel day */
    uint8_t hunt_prov_min;  /* forage yield range (provisions found) */
    uint8_t hunt_prov_max;
    uint8_t hunt_jackpot_min; /* jackpot haul range (big forage payoff) */
    uint8_t hunt_jackpot_max;
    uint8_t hunt_jackpot_chance; /* % chance a hunt pays the jackpot */
    uint8_t starve_prov_hp;    /* Unused: starvation no longer deals HP
                                * damage (the road never kills).  Kept so
                                * the journey compiler schema and all four
                                * route JSONs stay valid. */
    uint8_t starve_prov_every; /* Consecutive zero-provision turns before
                                * the hero faints (all routes use 2).  Only
                                * days that begin at zero provisions count:
                                * eating the last ration exactly is not
                                * going hungry. */
    uint8_t hunt_delay_min; /* forage detour range (extra steps) */
    uint8_t hunt_delay_max;
    uint8_t rest_heal;   /* HP restored by resting */
    uint8_t rest_delay;  /* extra steps a rest day adds */
    uint8_t study_save_min; /* map-study shortcut range (steps saved) */
    uint8_t study_save_max;
    uint8_t study_lost_min; /* map-study getting-lost range (extra steps) */
    uint8_t study_lost_max;
    uint8_t study_prov;  /* extra provisions a study day costs (on top) */
    uint8_t weather_weight[TRAVEL_WEATHER_COUNT]; /* roll weights (0 = off) */
    uint8_t weather_stay[TRAVEL_WEATHER_COUNT];   /* fifths chance the
     * condition holds tomorrow (0..5: 4 = 4/5 like sunny spells) */
    uint8_t weather_decay[TRAVEL_WEATHER_COUNT];  /* fifths lost per
     * consecutive day held (0..5: rain runs 4/5 3/5 2/5 1/5 with
     * stay 4 decay 1, then it must change -- unless the trip's single
     * change is already used, in which case the latched condition
     * holds (weather_max_shifts below always wins over decay) */
    int8_t weather_prov[TRAVEL_WEATHER_COUNT];  /* extra provisions/day */
    int8_t weather_hunt[TRAVEL_WEATHER_COUNT];  /* jackpot-chance delta
     * while this weather holds (-100..+100, added to the base) */
    uint8_t weather_max_shifts; /* weather changes allowed per trip
     * (1: at most rainy-then-sunny, never sunny-rainy-sunny again) */
    uint8_t method_count;
    /* Merchant gear tier for this road (1..3, from the journeys
     * supply block): the roadside merchant stocks exactly this tier
     * per slot (lantern clamps to its 2-tier max).  Sits with the
     * other supply fields ahead of the methods array so the fixed
     * route loader covers it in its first banked copy (banks cannot
     * share ROM data, and every extra copy costs fixed-bank bytes).
     * Appending here shifts the methods array by one: LAYOUT_FIELDS
     * and the compiler emitter move with it (pins fail loudly). */
    uint8_t gear_tier;
    TravelMethod methods[TRAVEL_METHODS_MAX];
} TravelRoute;

/* One choice outcome branch (shared by success and failure paths). */
typedef struct {
    char text[TRAVEL_TEXT_LEN + 1];
    uint8_t battle; /* battle-event index or 0xFF (non-fight) */
    int16_t gold;   /* gold delta (floored at zero) */
    int8_t prov;    /* +/- provisions (floored at zero) */
    int8_t heal;    /* HP restored (capped at max) */
    int8_t hurt;    /* HP damage (can kill: cold game over) */
    int8_t delay;   /* extra steps added (detour) */
    int8_t save;    /* steps shaved (arrives at zero) */
    int8_t days;    /* extra days burned (starvation applies) */
} TravelOutcome;

typedef struct {
    uint8_t kind;
    uint8_t battle;                 /* battle events: BATTLE_* table id */
    char enemy_name[TRAVEL_NAME_LEN + 1];
    uint8_t enemy_hp;
    int16_t victory_gold;           /* battle: loot gold on victory */
    uint8_t victory_days;           /* battle: days the fight costs */
    int8_t victory_provisions;      /* battle: loot provisions on victory */
    uint8_t late_hp;                /* battle: enemy_hp once DAY hits zero */
    char text[TRAVEL_TEXT_LEN + 1]; /* prompt (all kinds) */
    uint8_t weather_mask; /* bit w set = stages while weather w holds
     * (0xFF = any weather; compiler-checked whitelist) */
    char opt_label[2][TRAVEL_OPT_LEN + 1]; /* choice option labels */
    uint8_t opt_risk[2];            /* % chance option FAILS (pre-scaled) */
    TravelOutcome opt_ok[2];        /* success branches (opt1, opt2) */
} TravelEvent;

typedef struct {
    TravelOutcome opt[2];           /* failure branches (opt1, opt2) */
} TravelEventFail;

/* One weather interaction: additive deltas applied to an option's
 * numbers (both branches) while that weather is active.  Sparse table
 * (bank 14): only declared (event, option, weather) triples emit. */
typedef struct {
    uint8_t event;
    uint8_t option;  /* 0 = opt1, 1 = opt2 */
    uint8_t weather; /* TRAVEL_WEATHER_* */
    int8_t hurt;
    int8_t delay;
    int8_t save;
    int8_t days;
    int8_t prov;
} TravelWxMod;

extern const TravelRoute g_travel_routes[];
extern const uint8_t g_travel_route_count;
extern const TravelEvent g_travel_events[];
extern const uint8_t g_travel_event_count;
/* Parallel fail-outcome table (same generated file, ROM bank 14):
 * fail[i] holds both options' failure branches for event i. */
extern const TravelEventFail g_travel_event_fails[];
/* Sparse weather-interaction table (same generated file, bank 14). */
extern const TravelWxMod g_travel_wxmods[];
extern const uint8_t g_travel_wxmod_count;

/* Transient travel state (WRAM BSS, travel.c).  Zero at boot covers
 * inactive (AGENTS.md 52.27: no nonzero initializer). */
extern uint8_t g_travel_active;
extern uint8_t g_travel_route;
extern uint8_t g_travel_method;
extern uint8_t g_travel_supply; /* supply merchant open (pre-travel shop) */
extern uint8_t g_travel_total;
extern uint8_t g_travel_left;
extern uint8_t g_travel_event;
extern uint8_t g_travel_choice;
extern uint8_t g_travel_qty;   /* supply-shop quantity selector (1..99) */
extern uint8_t g_travel_shop_msg; /* supply-shop message (TRAVEL_SHOP_MSG_*) */
extern uint8_t g_travel_msg;
extern uint8_t g_travel_wrate; /* effective provisions/day, baked by the
                                * forecast peek every frame (bank 11) for
                                * the journey HUD row -- one source of
                                * truth with the burn path. */
extern uint8_t g_travel_seen;    /* an event rolled this journey (guarantee) */
extern uint8_t g_travel_in_ruins; /* suspended in ruins (1=boss alive, 2=boss dead) */
extern uint8_t g_travel_ruins_step; /* step (g_travel_left) to offer ruins, or 0 */
extern uint8_t g_travel_amount;  /* camp result size (provisions/heal/steps saved) */
extern uint8_t g_travel_extra;   /* camp detour size (extra steps added) */
extern uint8_t g_travel_noprov;  /* consecutive zero-provision days (faint at 2) */
extern uint8_t g_travel_faint;   /* pending faint outcome (TRAVEL_FAINT_* or NONE) */
extern uint8_t g_travel_origin_scene; /* journey start (faints may send you back) */
extern uint8_t g_travel_origin_x;
extern uint8_t g_travel_origin_y;
extern uint16_t g_travel_rng;    /* camp-action RNG stream (banked bodies) */
extern uint16_t g_travel_wxrng;  /* weather RNG stream (banked bodies):
                                  * seeded once per journey from the
                                  * travel stream; rolled only by weather
                                  * rolls and the forecast peek (which
                                  * clones + restores it) */
extern uint8_t g_travel_failed;  /* last choice failed its risk roll */
extern uint8_t g_travel_broken;  /* gear slots broken to 0% this trip
                                  * (TRAVEL_BROKEN_* bits): tb_wear_step
                                  * latches them as items are removed;
                                  * the broke popup consumes them. */
/* White track dots (travel-tileset.csv "step marker"): 4-6 per
 * journey at distinct track cols 4-15.  Pure progress marks since the
 * day/night leg rework (no menu stops): the hero marches past them
 * and the dusk camp holds the one decision per day.  Thresholds are
 * still day-indexed so dots extinguish as trip days complete. */
#define TRAVEL_MARKERS_MIN 4
#define TRAVEL_MARKERS_MAX 6
#define TRAVEL_MARKER_COL_MIN 4
#define TRAVEL_MARKER_COL_MAX 15
extern uint8_t g_travel_mpos[TRAVEL_MARKERS_MAX]; /* checkpoint track cols */
extern uint8_t g_travel_mthr[TRAVEL_MARKERS_MAX]; /* reach thresholds */
extern uint8_t g_travel_mcount; /* checkpoints placed this journey */
extern uint8_t g_travel_mdone;  /* checkpoints consumed (ordered prefix) */
extern uint8_t g_travel_mpending; /* active checkpoint index, or NONE */
extern uint8_t g_travel_warn;       /* starving-blink repaint request, paint-armed */
extern uint8_t g_travel_marching;   /* 1 = auto-marching to next checkpoint */
extern uint8_t g_travel_march_tick; /* frame counter between march steps */
extern uint8_t g_travel_slow;       /* 1 = slowed until next checkpoint */
/* Day/night leg state (docs/new-travel-experiment.md §3-§5, §10).
 * Transient WRAM BSS, zero at boot (AGENTS.md §52.27):
 * daylight = remaining budget this leg, night = 1 once exhausted,
 * day = 1-indexed trip day, leg_step/leg_total = micro-step progress,
 * camp = 1 while the dusk camp menu holds the march,
 * ambient_event = pinned ambient table index for this leg (or NONE),
 * ambient_step = leg_step at which it stages,
 * ambient_seen = bitmask of ambient table indices shown this trip. */
extern uint8_t g_travel_daylight;
extern uint8_t g_travel_night;
extern uint8_t g_travel_day;
extern uint8_t g_travel_leg_step;
extern uint8_t g_travel_leg_total;
extern uint8_t g_travel_camp;
extern uint8_t g_travel_ambient_event;
extern uint8_t g_travel_ambient_step;
extern uint8_t g_travel_ambient_seen0;
extern uint8_t g_travel_ambient_seen1;
/* Nightfall choice (1 while the MAKE CAMP / MARCH ON prompt holds the
 * march) and the dusk-study carry (signed micro-step delta applied
 * to the next leg at dawn, then cleared).  Transient WRAM, BSS zero. */
extern uint8_t g_travel_nightask;
extern int8_t g_travel_study_carry;
/* Active ambient weather (TRAVEL_WEATHER_* or NONE) + hold bookkeeping:
 * g_travel_weather_held counts consecutive days under the current
 * condition (drives the stay/decay fifths roll), g_travel_weather_shifts
 * counts changes used against the route's weather_max_shifts latch.
 * BSS zero boots CLEAR with no days held; travel_clear_state resets to
 * NONE at journey start, so the boot value never applies. */
extern uint8_t g_travel_weather;
extern uint8_t g_travel_weather_held;
extern uint8_t g_travel_weather_shifts;
/* Forecast-strip history + peek (rows 16-17): the last four observed
 * step weathers (ring indexed step & 3, written by travel_advance) and
 * the next four predicted weathers (written by the bank-11 peek body
 * from a cloned RNG/state, so looks never consume the live stream).
 * History is immutable (trip extensions append, shortcuts drop the
 * tail); the strip re-derives from live state every paint, so no
 * explicit recompute runs on length changes. */
extern uint8_t g_travel_wx_hist[4];
extern uint8_t g_travel_wx_future[4];

/* Staged table rows (travel.c WRAM, copied from bank 14 on stage,
 * read by logic and render from WRAM -- never map a ROM window
 * around a render).  Non-static so the banked bodies (paint, camp
 * and burn logic) read them directly; fixed code keeps using the
 * row accessors below. */
extern TravelRoute s_route;
extern TravelEvent s_event;
extern TravelEventFail s_event_fail;

/* Compact ambient flavor table (travel_ambient_content.c, ROM bank 17):
 * one pinned beat per leg, read directly by the bank-17 dawn/pin bodies
 * (same bank, no banked_copy).  16 entries max (WRAM seen bitmask). */
typedef struct {
    char text[TRAVEL_TEXT_LEN + 1];
    uint8_t weather_mask; /* bit w set = stages while weather w holds */
    uint16_t act_mask;    /* bit (a-1) set = admits act a */
} TravelAmbient;

extern const TravelAmbient g_travel_ambients[];
extern const uint8_t g_travel_ambient_count;

/* No-arg banked weather-bake, pool-pick & starve-pick bodies (emitted into
 * travel_content.c, ROM bank 14, next to the tables they read). */
void travel_wx_apply_banked(void);
void travel_pool_pick_banked(void);
void travel_starve_battle_banked(void);
/* Forecast peek (bank 17): clones the weather stream + latch, rolls
 * four days ahead with the same stay/decay/latch walk and parks them
 * in g_travel_wx_future, then restores the live state.  Also bakes the
 * effective ration rate for the HUD row.  Called from fixed code before
 * paint; the paint never rolls. */
void travel_wx_peek_banked(void);
/* Supply-shop bodies (bank 16, src/game/travel_supply_banked.c): the
 * provisions/gear buy bodies shared with the voyage board.  One
 * declaration each, here -- never duplicated per-TU. */
void travel_supply_qty_banked(void);
void travel_supply_buy_banked(void);
void travel_supply_gear_banked(void);
/* Voyage-board paint (bank 16, same file). */
void travel_plan_paint_banked(void);
/* Plan update (bank 16, same file): handles all board input; reports
 * TRAVEL_PLAN_RES_* in g_bk_byte_a (method in g_bk_byte_b for START).
 * The fixed wrapper acts on START/EXIT; buys run inline same-bank. */
void travel_plan_update_banked(void);
/* Plan preview (bank 17, src/game/travel_logic_banked.c): stages the
 * previewed method's DAYS into g_travel_total, dynamic PROV NEED into
 * g_travel_left, the 4-day forecast into g_travel_wx_future, and the
 * first-day burn rate into g_travel_wrate.  Idempotent (clones and
 * restores the weather stream); runs every plan frame before paint. */
void travel_plan_preview_banked(void);
/* Deterministic board weather seed (bank 17, same file): seeds
 * g_travel_wxrng from origin scene, route, and Convergence day without
 * touching the shared RNG or g_travel_rng. */
void travel_board_seed_banked(void);
/* Day/night leg bodies (bank 17, src/game/travel_logic_banked.c):
 * dawn resets the leg (weather roll, daylight budget, ambient pin),
 * daylight_tick burns one budget per micro-step and latches night,
 * camp_sleep resolves SLEEP (burn/heal/day advance/dawn or arrive),
 * camp_buy resolves the quartermaster PROV buy (closed at night). */
void travel_dawn_banked(void);
void travel_daylight_tick_banked(void);
void travel_camp_sleep_banked(void);
void travel_camp_study_banked(void);
void travel_step_banked(void);
void travel_camp_update_banked(void);

/* Plan update outcome codes (g_bk_byte_a; method in g_bk_byte_b for START). */
#define TRAVEL_PLAN_RES_NONE  0
#define TRAVEL_PLAN_RES_START 3
#define TRAVEL_PLAN_RES_EXIT  4

/* Shared paint scratch (WRAM BSS, defined once in travel.c).  The
 * journey paint (bank 13) and the voyage-board paint (bank 16) never
 * run in the same frame (fixed-dispatch if/else), so they share one
 * set instead of paying for two (follows the item screens' s_ic_*
 * pattern).  Helpers stay duplicated per bank (AGENTS.md 52.11.1
 * forbids cross-bank calls); only the data is shared. */
extern char g_tp_line[21];
extern uint8_t g_tp_row_used[18];
extern uint8_t g_tp_n;
extern volatile uint8_t *g_tp_dst;
extern char *g_tp_buf;

/* Per-frame input/logic for the journey screen. */
void travel_update(struct Game *g);

/* No-arg banked paint body (travel_paint_banked.c, ROM bank 13). */
void travel_paint_banked(void);
void travel_hero_step_banked(void);

/* HERO-tab gear rows 11-14 (travel_gear_status_banked.c, ROM bank 15,
 * travel-demo only): material + durability per slot.  No-arg banked
 * body, same staging as the other paint bodies (g_bk_ptr_a = Game*). */
void travel_gear_status_banked(void);

/* ── Journey scenery strips (travel_art_content.c, ROM bank 14) ───
 * Per-route 16-wide grove+vista art for rows 2-3 (screen cols 2-17).
 * All strips paint (extra ramps share the free CRAM slots 4/6/7
 * cyclically, so those render approximately -- text/box/floors/
 * markers/heart own 0-3/5). Mirror of the generator's TravelArtStrip
 * -- keep in sync when the emit changes.
 *
 * Bank-13 paint reads the ACTIVE route's cells/pals/ramps from the
 * WRAM staging copies below (bank 13 was full for the art tables);
 * the shared tile pool is streamed by the bank-14 chrome loader
 * (same bank as the tables).  Fixed code fills the staging copies
 * at journey start (travel_load_route). */
typedef struct {
    uint8_t origin_tileset;
    uint8_t dest_tileset;
    uint8_t cells[32];
    uint8_t pals[32];
    uint8_t ramps[24];
    uint8_t floor_o[3];
    uint8_t floor_d[3];
} TravelArtStrip;

extern const uint8_t travel_art_tiles[];
extern const uint8_t travel_art_tile_count;
extern const uint8_t travel_art_strip_count;
extern const TravelArtStrip travel_art_strips[];

/* WRAM staging of the active route's strip (filled by travel_load_route
 * from the bank-14 tables; read by the bank-13 paint every frame). */
extern uint8_t g_travel_strip_cells[32];
extern uint8_t g_travel_strip_pals[32];
extern uint8_t g_travel_strip_ramps[24];
extern uint8_t g_travel_strip_valid;

/* ── Travel chrome tiles (assets/travel-tile.png, 20x3 sheet) ──────
 * Invariant journey UI: box, icons, label slices, progress markers,
 * forest floors. Names follow assets/travel-tileset.csv in sheet
 * row-major order. Loaded by travel_chrome_load_banked() into the
 * journey-owned VRAM window (UI_TILE_TRAVEL_CHROME_BASE + id) on
 * every journey first-entry; battle/menu/dice streams may clobber
 * the window afterwards (full repaint restreams). Scenery rows keep
 * using the world tileset window (128+). */
#define UI_TILE_TRAVEL_CHROME_BASE 208u
#define UI_TILE_TRAVEL_CHROME_COUNT 40u

/* Label-slice window (second half of the travel chrome sheet, row 2
 * cols 0-9): the SUPPLIES LEFT / DAYS LEFT word fragments + the /DAY
 * cost tail.  Lives at VRAM 198-207 -- free on the journey screen
 * (strip art ends at 157, the chrome window starts at 208) and clear
 * of battle art (128-163), buttons (176-185) and menus (208+); the
 * overworld tileset reload restores the block on exit (same
 * time-share contract as the chrome window). */
#define UI_TILE_TRAVEL_LABEL_BASE 198u
#define UI_TILE_TRAVEL_LABEL_COUNT 10u

/* Boot-loaded combat HP (heart) icon: streamed by the bank-3 card-tile
 * loader at boot and never clobbered on the journey screen (world and
 * battle art live at 128+, UI chrome at 96-127 is boot-stable). The
 * ow_hud status hearts (208-211) can NOT be used here: the chrome
 * window overwrites them on journey entry (overworld restreams them
 * on exit, same time-share contract). */
#define UI_TILE_TRAVEL_HEART 113u

#define TCHROME_TOP_LEFT_BOX_CORNER 0u
#define TCHROME_TOP_BOX 1u
#define TCHROME_TOP_RIGHT_BOX_CORNER 2u
#define TCHROME_LEFT_BOX_SIDE 3u
#define TCHROME_BOX_BACKGROUND 4u
#define TCHROME_RIGHT_BOX_SIDE 5u
#define TCHROME_BOTTOM_LEFT_BOX_CORNER 6u
#define TCHROME_BOTTOM_BOX 7u
#define TCHROME_BOTTOM_BOX_CURSOR 8u
#define TCHROME_BOTTOM_RIGHT_BOX_CORNER 9u
#define TCHROME_HUNT_ICON_BOW 10u
#define TCHROME_REST_ICON_BED 11u
#define TCHROME_STUDY_GLASS_ICON 12u
#define TCHROME_STUDY_MAP_ICON 13u
#define TCHROME_H_ICON 14u
#define TCHROME_UN_ICON 15u
#define TCHROME_T_FOR_HUNT_ICON 16u
#define TCHROME_R_ICON 17u
#define TCHROME_ES_ICON 18u
#define TCHROME_T_FOR_REST_ICON 19u
#define TCHROME_ST_ICON 20u
#define TCHROME_UD_ICON 21u
#define TCHROME_YM_ICON 22u
#define TCHROME_AP_ICON 23u
#define TCHROME_B_BUTTON_ICON 24u
#define TCHROME_CO_ICON 25u
#define TCHROME_NT_ICON 26u
#define TCHROME_IN_ICON 27u
#define TCHROME_UE_ICON 28u
#define TCHROME_FOREST_FLOOR_ICON_1 29u
#define TCHROME_FOREST_FLOOR_ICON_2 30u
#define TCHROME_FOREST_FLOOR_ICON_3 31u
#define TCHROME_START_MARKER_BROWN_TOP 32u
#define TCHROME_BLACK_EMPTY_BROWN_TOP 33u
#define TCHROME_STEP_MARKER_BROWN_TOP 34u
#define TCHROME_ENDING_FLAG_MARKER_BROWN_TOP 35u
#define TCHROME_SUPPLIES_ICON 36u
#define TCHROME_WEATHER_POINTER 37u
#define TCHROME_WEATHER_SUN 38u
#define TCHROME_WEATHER_RAIN 39u
#define TCHROME_S_ICON 40u
#define TCHROME_UP_ICON 41u
#define TCHROME_PL_ICON 42u
#define TCHROME_IES_ICON 43u
#define TCHROME_LE_ICON 44u
#define TCHROME_FT_ICON 45u
#define TCHROME_DA_ICON 46u
#define TCHROME_YS_ICON 47u
#define TCHROME_SLASH_D_ICON 48u
#define TCHROME_AY_ICON 49u

/* Journey scenery strip VRAM window (shared tile pool streamed by the
 * bank-14 chrome loader; per-route CRAM ramps painted by bank 13). */
#define TP_STRIP_VRAM_BASE 128u

/* One-shot chrome streamer (travel_chrome_content.c, ROM bank 14). */
void travel_chrome_load_banked(void);
void travel_stage_strip_banked(void);

#endif /* TRAVEL_H */
