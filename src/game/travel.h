#ifndef TRAVEL_H
#define TRAVEL_H

/* Travel-demo journey slice (travel-demo ROM only, TRAVEL_SRCS).
 * Tick-based road travel (docs/new-travel-experiment.md): each 24h
 * cycle is 24 ticks (16 day + 8 night, 8 day ticks on snow); every
 * marched micro-step (auto or B, identical cost) burns 1 tick toward
 * a randomly-rolled step marker. Reach it by day for the camp menu;
 * pass the day ticks mid-leg and the night choice opens (PRESS ON
 * through the dark or MAKE CAMP rough on the spot).
 * Random pool events stage per micro-step (ambush, ruins, NPC
 * meetings); their delays cost ticks, which is what causes nights.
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
#define TRAVEL_DEST_LEN 8
#define TRAVEL_METHODS_MAX 2
#define TRAVEL_DANGER_MAX 4
#define TRAVEL_WX_FORECAST_MAX 5
#define TRAVEL_BOARD_ROUTES_MAX 4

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

#define TRAVEL_EVENT_NONE 0xFF

/* Journey screen views (travel_paint_banked.c render switch). */
#define TRAVEL_VIEW_CAMP 0
#define TRAVEL_VIEW_AMBUSH 1
#define TRAVEL_VIEW_HELP 2
#define TRAVEL_VIEW_MSG 3
#define TRAVEL_VIEW_SUPPLY 4
#define TRAVEL_VIEW_RUINS 5
#define TRAVEL_VIEW_MARCHING 6
#define TRAVEL_VIEW_MORNING 7
#define TRAVEL_VIEW_NIGHT 8

/* Result message ids (g_travel_msg). */
#define TRAVEL_MSG_NONE 0
#define TRAVEL_MSG_HELPED 1
#define TRAVEL_MSG_IGNORED 2
#define TRAVEL_MSG_WON 3
#define TRAVEL_MSG_HUNTED 5
#define TRAVEL_MSG_STUDIED 7
#define TRAVEL_MSG_HUNT_HURT 9
#define TRAVEL_MSG_FAINTED 11
#define TRAVEL_MSG_BROKE 12
#define TRAVEL_MSG_CAMPED 13
#define TRAVEL_MSG_WAKE 14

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
 * signpost turns the hero away with a dialogue box).  The gate sits
 * at 8: an empty pack cannot walk, a near-empty one walks hungry.
 * Preparation before travel: stock up at the merchant first. */
#define TRAVEL_MIN_PROVISIONS 8u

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
#define TRAVEL_RES_BATTLE 3

/* Camp decision menu (CAMP view, g_travel_choice order).  SLEEP stays
 * the night (day + night pass); HUNT forages around the camp and
 * STUDY banks a shortcut for the next dawn, both only while the
 * clock still fits them before nightfall; PROV buys provisions at
 * the route price on trading-post camps only (g_travel_merchant);
 * CONTINUE marches on at once (rolls the next leg, burns nothing).
 * B anywhere sleeps (mandatory stop).  Arrival camps only happen by
 * day, so SLEEP is always a safe sleep. */
#define TRAVEL_CAMP_SLEEP 0
#define TRAVEL_CAMP_HUNT 1
#define TRAVEL_CAMP_STUDY 2
#define TRAVEL_CAMP_PROV 3
#define TRAVEL_CAMP_CONTINUE 4
/* Camp menu cursor max (rows cycle with wrap; unavailable rows are
 * skipped by the input body and blanked by paint). */
#define TRAVEL_CAMP_MAX 4

/* Unified menu/wrap outcomes (bank-17 menu/sleep/wrap bodies in
 * g_bk_byte_a; QTY direction rides in g_bk_byte_b, sfx in g_bk_byte_c). */
#define TRAVEL_MENUUI_NONE 0
#define TRAVEL_MENUUI_MARCH 1
#define TRAVEL_MENUUI_MSG 2
#define TRAVEL_MENUUI_AMBUSH 3
#define TRAVEL_MENUUI_SLEEP_AMBUSH 4
#define TRAVEL_MENUUI_QTY 5
#define TRAVEL_MENUUI_BUY 6
#define TRAVEL_MENUUI_FAINT 7
#define TRAVEL_MENUUI_RAID 8

/* Morning menu (MORNING view, g_travel_choice order).  Every dawn
 * opens it: HUNT (+6 ticks, +3 progress, forage) and STUDY (+4 ticks,
 * shortcut) cost ticks; RAID storms the route's same-biome
 * arena detour (ruins-like suspend/resume, +1 travel day burned on
 * exit: the raid costs exactly one day); MARCH (or B anywhere in the menu) resumes walking. */
#define TRAVEL_MORNING_HUNT 0
#define TRAVEL_MORNING_STUDY 1
#define TRAVEL_MORNING_RAID 2
#define TRAVEL_MORNING_MARCH 3
#define TRAVEL_MORNING_MAX 3
/* Morning action tick costs (docs/new-travel-experiment.md §3). */
#define TRAVEL_MORNING_HUNT_TICKS 6u
#define TRAVEL_MORNING_HUNT_PROGRESS 3u
#define TRAVEL_MORNING_HUNT_PROV_COST 2
#define TRAVEL_MORNING_STUDY_TICKS 4u
/* RAID costs no ticks: the whole raid is the +1 day burned on exit. */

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
 * gear_shop_generated.h (bank-16/17 shop prices), gear_logic_generated.h
 * (bank-17 logic), and gear_names_generated.h (bank-15 HERO names).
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

/* Voyage-plan board & shop rows (g_travel_choice order).
 * Signpost board (TRAVEL_PHASE_BOARD) cycles DEST (TO: selector),
 * METHOD (BY: selector), and GO ([START] TRAVEL); B exits.
 * Roadside merchant shop (TRAVEL_PHASE_SHOP) keeps PROV..LEAVE (2..6). */
#define TRAVEL_PLAN_DEST     0
#define TRAVEL_PLAN_METHOD   1
#define TRAVEL_PLAN_PROV     2
#define TRAVEL_PLAN_BOOTS    3
#define TRAVEL_PLAN_UMBRELLA 4
#define TRAVEL_PLAN_LANTERN  5
#define TRAVEL_PLAN_LEAVE    6
#define TRAVEL_PLAN_GO       7
#define TRAVEL_PLAN_MAX      7

/* Voyage-shop message (g_travel_shop_msg, row 17 like the main shop). */
#define TRAVEL_SHOP_MSG_NONE    0
#define TRAVEL_SHOP_MSG_BOUGHT  1
#define TRAVEL_SHOP_MSG_POOR    2
#define TRAVEL_SHOP_MSG_OWNED   3
#define TRAVEL_SHOP_MSG_FULL    4
#define TRAVEL_SHOP_MSG_NEEDPROV 5

/* Auto-march cadence (frames per micro-step) and contextual
 * open-road roll odds (out of 256 per micro-step tick). */
#define TRAVEL_MARCH_FRAMES 16u
#define TRAVEL_STARVE_AMBUSH_CHANCE 28u
#define TRAVEL_MERCHANT_LOW_PROV 6
#define TRAVEL_MERCHANT_CHANCE 24u

/* 24h tick cycle (docs/new-travel-experiment.md): 16 day ticks + 8
 * night ticks per day; snow days run 8 day ticks.  One marched
 * micro-step (auto or B) costs exactly 1 tick.  Marker distance is
 * rolled per leg in ticks (boots shave the roll, floored). */
#define TRAVEL_DAY_TICKS 16u
#define TRAVEL_NIGHT_TICKS 8u
#define TRAVEL_SNOW_DAY_TICKS 8u
/* Marker distance floor (ticks): boots shave the rolled range,
 * but never below this. */
#define TRAVEL_MARKER_FLOOR 3u
/* Unlit rough-sleep night ambush (~1/3, up from the old 1/5 REST risk). */
#define TRAVEL_CAMP_ROUGH_AMBUSH_CHANCE 35u

/* One way to travel a route: paid instant (steps 0, no events) or a
 * slow foot slog. Two pools: pool_* is the open-road event pool
 * (sampled per micro-step at frequency); surprise_* is the ambush /
 * rare-find pool (sampled for starve / night-press / rough-sleep
 * ambushes). Fixed-size rows (bank 14, read via banked_copy; no
 * pointers). Costs/steps/pools validated by journey_compile.py. */
typedef struct {
    char name[TRAVEL_NAME_LEN + 1];
    int16_t cost_gold;
    uint8_t steps;     /* 0 = instantaneous, no events */
    uint8_t frequency; /* open-road event roll odds (per step, out of 256 vs rng low byte) */
    uint8_t pool_count;     /* marker pool (pinned dots) */
    uint8_t pool_event[TRAVEL_POOL_MAX];
    uint8_t pool_weight[TRAVEL_POOL_MAX];
    uint8_t surprise_count; /* surprise pool (rare rolls) */
    uint8_t surprise_event[TRAVEL_SURPRISE_MAX];
    uint8_t surprise_weight[TRAVEL_SURPRISE_MAX];
    uint8_t danger;         /* compile-time danger rating (0..TRAVEL_DANGER_MAX skulls) */
} TravelMethod;

typedef struct {
    char name[TRAVEL_TEXT_LEN + 1];
    uint8_t dest_scene;
    uint8_t act;         /* road act (pools admit only matching events) */
    uint8_t dest_x;
    uint8_t dest_y;
    uint8_t raid_scene;  /* morning-RAID arena (same biome as origin) */
    uint8_t raid_x;      /* arena spawn (compiled from the route JSON) */
    uint8_t raid_y;
    uint8_t raid_music;  /* arena track (MUSIC_*, from the arena level) */
    uint8_t raid_max_left; /* hostiles allowed alive on raid exit
                            * (floor(20%) of the arena's hostile count;
                            * the gate counts live hostiles against this) */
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
    /* Per-marker quartermaster bitmask (bit i = camp i has a PROV
     * trader; compiled from the route JSON "camps" list, capped at
     * 16 markers).  Lives last so no existing offset moves and the
     * verifier's hardcoded weather-block reads keep working. */
    uint16_t camp_merchants;
    /* Indicative trip length in days (route JSON "days"): the board
     * estimate only.  Shortcuts and delays change the actual count,
     * which the journey tallies up and settles at arrival. */
    uint8_t est_days;
    /* Per-leg marker distance range in ticks (route JSON
     * "marker_min"/"marker_max", default 5..12): the dawn roll for
     * this road.  Short ranges sleep every night; long ranges
     * strand the march outdoors. */
    uint8_t marker_min;
    uint8_t marker_max;
    /* Short destination label for the voyage-board TO: selector. */
    char dest_name[TRAVEL_DEST_LEN + 1];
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

/* Journey phase (g_travel_phase, BSS zero = TRAVEL_PHASE_BOARD).
 * One explicit state replaces the overlapping supply/shop/marching/
 * morning/night booleans; g_travel_event and g_travel_msg sit on top
 * as modal overlays returning to the active phase on dismiss. */
typedef enum {
    TRAVEL_PHASE_BOARD = 0,        /* signpost voyage overview */
    TRAVEL_PHASE_SHOP = 1,         /* roadside merchant shop */
    TRAVEL_PHASE_MARCHING = 2,     /* auto-marching by day */
    TRAVEL_PHASE_MORNING = 3,      /* dawn HUNT/STUDY/SLEEP/MARCH menu */
    TRAVEL_PHASE_CAMP = 4,         /* marker-camp decision menu */
    TRAVEL_PHASE_NIGHT_CHOICE = 5, /* mid-leg nightfall PRESS ON / MAKE CAMP */
    TRAVEL_PHASE_NIGHT_PRESS = 6   /* pressing on through the dark */
} TravelPhase;

/* Transient travel state (WRAM BSS, travel.c).  Zero at boot covers
 * inactive (AGENTS.md 52.27: no nonzero initializer). */
extern uint8_t g_travel_active;
extern uint8_t g_travel_phase; /* TravelPhase */
extern uint8_t g_travel_route;
extern uint8_t g_travel_method;
extern uint8_t g_travel_total;
extern uint8_t g_travel_left;
extern uint8_t g_travel_event;
extern uint8_t g_travel_choice;
extern uint8_t g_travel_qty;   /* supply-shop quantity selector (1..99) */
extern uint8_t g_travel_shop_msg; /* supply-shop message (TRAVEL_SHOP_MSG_*) */
extern uint8_t g_travel_msg;
extern uint8_t g_travel_wrate; /* effective provisions/day, baked by the
                                * forecast peek every frame (bank 17) for
                                * the journey HUD row -- one source of
                                * truth with the burn path. */
/* Detour flag values (g_travel_in_ruins): which suspended zone the
 * journey is parked in, if any.  Victory/defeat paths treat every
 * non-zero value as "in a detour" (ordinary world battles, return to
 * the overworld); only the resume path branches on the kind. */
#define TRAVEL_DETOUR_NONE 0
#define TRAVEL_DETOUR_RUINS 1
#define TRAVEL_DETOUR_RAID 2
extern uint8_t g_travel_in_ruins; /* suspended in a detour zone: 0 none,
 * 1 Eagle ruins, 2 morning-raid arena (ruins-like suspend/resume;
 * victory/defeat paths treat both as "in ruins"). */
extern uint8_t g_travel_raid_max_left; /* staged raid survivor allowance
 * (tb_morning_raid copies s_route.raid_max_left; read by the banked
 * border gate in scene_load.c) */
extern uint8_t g_travel_ruins_step; /* step (g_travel_left) to offer ruins, or 0 */
extern uint8_t g_travel_amount;  /* camp result size (provisions/heal/steps saved) */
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
/* White step-marker dots: one per trip marker, evenly spaced on
 * the strip; reaching a dot IS the camp (safe sleep).  Dots past the
 * camps opened so far stay lit; opened ones go dark. */
#define TRAVEL_DOT_MAX 16
extern uint8_t g_travel_mpos[TRAVEL_DOT_MAX]; /* camp dot track cols */
extern uint8_t g_travel_mcount; /* camp dots placed this journey */
extern uint8_t g_travel_warn;       /* starving-blink repaint request, paint-armed */
extern uint8_t g_travel_march_tick; /* frame counter between march micro-steps */
/* Tick clock (docs/new-travel-experiment.md): ticks within the day
 * (0-23, dawn is 06:00), ticks of marching left to the marker,
 * dawns elapsed. */
extern uint8_t g_travel_tick;
extern uint8_t g_travel_mdist;
extern uint8_t g_travel_day;
/* Camp-study shortcut bank (ticks shaved off the NEXT dawn's marker
 * roll; consumed by travel_dawn_banked, floored at zero). */
extern uint8_t g_travel_study_bank;
/* Frame-interpolated hero position (px along the strip, 0-120):
 * advanced once per frame by the bank-17 stride update (which also
 * writes shadow_OAM). */
extern uint8_t g_travel_hero_px;
/* Trip day tally (every burned day, dawn or victory): counts UP all
 * trip and pays out against the global Convergence countdown once,
 * at arrival.  The board estimate stays indicative. */
extern uint8_t g_travel_trip_days;
/* Dawn hour (06:00): tick 0 of every day.  Clock hour = (dawn + tick)
 * mod 24, computed with a subtract loop (no % anywhere). */
#define TRAVEL_DAWN_HOUR 6u
/* Night menu (NIGHT view, g_travel_choice order). */
#define TRAVEL_NIGHTOPT_PRESS 0
#define TRAVEL_NIGHTOPT_CAMP 1
#define TRAVEL_NIGHT_MAX 1
/* Press-on night ambush odds (~44% per micro-step tick, up from ~1/3). */
#define TRAVEL_NIGHT_PRESS_AMBUSH_CHANCE 112u
/* 1 while a rough-sleep ambush battle is staged so winning settles
 * the night and opens dawn instead of re-opening nightfall. */
extern uint8_t g_travel_sleep_pending;
extern uint8_t g_travel_merchant; /* 1 while the open camp is a trading
 * post (its camp_merchants bit): the camp menu gains the PROV row */
extern uint8_t g_travel_camp;     /* camps opened this trip (0-based reach
 * order for the quartermaster bitmask; event delays inflate
 * g_travel_left, so the index cannot derive from it) */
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
 * day weathers (ring indexed by day, written by travel_dawn) and
 * the next four predicted weathers (written by the bank-11 peek body
 * from a cloned RNG/state, so looks never consume the live stream).
 * The strip re-derives from live state every paint, so no
 * explicit recompute runs on length changes. */
extern uint8_t g_travel_wx_hist[4];
extern uint8_t g_travel_wx_future[TRAVEL_WX_FORECAST_MAX];
/* Multi-destination signpost route list (WRAM BSS, travel.c): populated
 * on board open (default 1 route; signposts with multiple destinations
 * populate up to TRAVEL_BOARD_ROUTES_MAX entries for TO: cycling). */
extern uint8_t g_travel_board_routes[TRAVEL_BOARD_ROUTES_MAX];
extern uint8_t g_travel_board_route_count;
extern uint8_t g_travel_board_route_idx;

/* Staged table rows (travel.c WRAM, copied from bank 14 on stage,
 * read by logic and render from WRAM -- never map a ROM window
 * around a render).  Non-static so the banked bodies (paint, camp
 * and burn logic) read them directly; fixed code keeps using the
 * row accessors below. */
extern TravelRoute s_route;
extern TravelEvent s_event;
extern TravelEventFail s_event_fail;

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
/* Supply-shop buy & update bodies (bank 17, src/game/travel_logic_banked.c). */
void travel_supply_qty_banked(void);
void travel_supply_buy_banked(void);
void travel_supply_gear_banked(void);
void travel_plan_update_banked(void);
/* Voyage-board & shop paint (bank 16, src/game/travel_supply_banked.c). */
void travel_plan_paint_banked(void);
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

/* Plan update outcome codes (g_bk_byte_a; method in g_bk_byte_b for START). */
#define TRAVEL_PLAN_RES_NONE  0
#define TRAVEL_PLAN_RES_START 3
#define TRAVEL_PLAN_RES_EXIT  4
#define TRAVEL_PLAN_RES_ROUTE 5

/* Shared paint scratch (WRAM BSS, defined once in travel.c).  Both
 * journey paint (travel_paint_banked.c) and voyage-board/shop paint
 * (travel_supply_banked.c) live in bank 16 and share one copy of the
 * tp_* paint primitives via travel_paint_b16.h. */
extern char g_tp_line[21];
extern uint8_t g_tp_row_used[18];
extern uint8_t g_tp_n;
extern volatile uint8_t *g_tp_dst;
extern char *g_tp_buf;

/* Per-frame input/logic for the journey screen. */
void travel_update(struct Game *g);

/* No-arg banked paint body (travel_paint_banked.c, ROM bank 16). */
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

/* Voyage-board chrome windows (travel-tile.png rows 2..4, tiles 50..83)
 * streamed into the free 158..195 gap (clear of strip art 128..157,
 * START pill 178..180, labels 198..207, and chrome 208..247). */
#define UI_TILE_TRAVEL_BOARD_BASE 158u
#define UI_TILE_TRAVEL_BOARD_COUNT 20u
#define UI_TILE_TRAVEL_SIGN_BASE  181u
#define UI_TILE_TRAVEL_SIGN_COUNT 14u
#define UI_TILE_TRAVEL_ARROW      195u
#define UI_TILE_TRAVEL_ARROW_OBJ  196u
/* Sliding time-of-day indicator OAM entry (37, right before hero 38 and
 * spinner 39) and CGB OBJ palette slot 6 (sprites10: shade 3 = #755930
 * SPRITES/indicator, restored on overworld return by ui_restore_ow_oam). */
#define TRAVEL_CLOCK_SPRITE_NUM   37u
#define TRAVEL_CLOCK_OBJ_PAL      6u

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
#define TCHROME_BOX_TL 50u
#define TCHROME_BOX_T 51u
#define TCHROME_BOX_TR 52u
#define TCHROME_BOX_L 53u
#define TCHROME_BOX_R 54u
#define TCHROME_BOX_BL 55u
#define TCHROME_BOX_B 56u
#define TCHROME_BOX_BR 57u
#define TCHROME_SKULL 58u
#define TCHROME_MID_POLE 59u
#define TCHROME_FO_ICON 60u
#define TCHROME_RE_ICON 61u
#define TCHROME_CAS_ICON 62u
#define TCHROME_T_ICON 63u
#define TCHROME_DA_DANGER_ICON 64u
#define TCHROME_NG_ICON 65u
#define TCHROME_ER_ICON 66u
#define TCHROME_SIGN_1 67u
#define TCHROME_SIGN_2 68u
#define TCHROME_SIGN_3 69u
#define TCHROME_SIGN_4 70u
#define TCHROME_SIGN_5 71u
#define TCHROME_SIGN_6 72u
#define TCHROME_SIGN_7 73u
#define TCHROME_SIGN_8 74u
#define TCHROME_SIGN_9 75u
#define TCHROME_SIGN_10 76u
#define TCHROME_SIGN_11 77u
#define TCHROME_SIGN_12 78u
#define TCHROME_BOTTOM_POLE 79u
#define TCHROME_SIGN_13 80u
#define TCHROME_SIGN_14 81u
#define TCHROME_SIGN_15 82u
#define TCHROME_MOON_ICON 83u
#define TCHROME_TOTAL_COUNT 84u

/* Journey scenery strip VRAM window (shared tile pool streamed by the
 * bank-14 chrome loader; per-route CRAM ramps painted by bank 13). */
#define TP_STRIP_VRAM_BASE 128u

/* One-shot chrome streamer (travel_chrome_content.c, ROM bank 14). */
void travel_chrome_load_banked(void);
void travel_stage_strip_banked(void);

#endif /* TRAVEL_H */
