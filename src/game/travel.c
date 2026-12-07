#include "travel.h"
#include "travel_routes_generated.h"
#include "game.h"
#include <stddef.h>
#include "screen.h"
#include "scene.h"
#include "banked.h"
#include "audio.h"
#include "battle.h"
#include "input.h"
#include "rng.h"
#include "rpg/currency.h"
#include "rpg/deck.h"
#include "rpg/state.h"
#include "game_ids.h"

/* ── Transient travel state ────────────────────────────────────────
 * Demo-scoped WRAM (see travel.h): the journey never touches
 * GameState, saves, or snapshots.  All bytes BSS-zero at boot. */
uint8_t g_travel_active;
uint8_t g_travel_route;
uint8_t g_travel_method;
uint8_t g_travel_supply;
uint8_t g_travel_shop; /* merchant-shop vs signpost-overview (BSS zero) */
uint8_t g_travel_total;
uint8_t g_travel_left;
uint8_t g_travel_event;
uint8_t g_travel_choice;
uint8_t g_travel_qty;        /* supply-shop quantity selector (1..99, BSS zero) */
uint8_t g_travel_shop_msg;   /* supply-shop message (TRAVEL_SHOP_MSG_*, BSS zero) */
uint8_t g_travel_msg;
uint8_t g_travel_wrate;      /* effective provisions/day for the HUD row (BSS zero) */

/* Shared paint scratch (one set for the bank-13 journey paint and the
 * bank-16 board paint: the fixed dispatch runs exactly one per frame). */
char g_tp_line[21];
uint8_t g_tp_row_used[18];
uint8_t g_tp_n;
volatile uint8_t *g_tp_dst;
char *g_tp_buf;
uint8_t g_travel_seen;
uint8_t g_travel_in_ruins;
uint8_t g_travel_ruins_step;
uint8_t g_travel_amount;
uint8_t g_travel_extra;
uint8_t g_travel_noprov;
uint8_t g_travel_faint;
uint8_t g_travel_origin_scene;
uint8_t g_travel_origin_x;
uint8_t g_travel_origin_y;
uint16_t g_travel_rng;
uint16_t g_travel_wxrng;     /* weather RNG stream (banked bodies) */
uint8_t g_travel_failed;
uint8_t g_travel_weather;
uint8_t g_travel_weather_held;
uint8_t g_travel_weather_shifts;
uint8_t g_travel_wx_hist[4];
uint8_t g_travel_wx_future[4];
uint8_t g_travel_mpos[TRAVEL_DOT_MAX];
uint8_t g_travel_mcount;
uint8_t g_travel_warn;       /* starving-blink repaint request (paint-armed) */
uint8_t g_travel_marching;   /* 1 = auto-marching toward the marker */
uint8_t g_travel_march_tick; /* frame counter between march micro-steps */
uint8_t g_travel_slow;       /* retired (mosquito slow is gone); kept so
                              * the struct layout and old bodies compile */
uint8_t g_travel_tick;       /* clock tick within the day (0-23) */
uint8_t g_travel_mdist;      /* ticks of marching left to the marker */
uint8_t g_travel_study_bank; /* camp-study shortcut for the next dawn */
uint8_t g_travel_hero_px;    /* frame-interpolated hero strip px (0-120) */
uint8_t g_travel_day;        /* dawns elapsed this journey (weather index) */
uint8_t g_travel_trip_days;  /* every burned day (dawn or victory): counts up */
uint8_t g_travel_night;      /* night state (NONE/OPEN/PRESS, travel.h) */
uint8_t g_travel_morning;    /* 1 while the dawn menu holds the march */
uint8_t g_travel_merchant;   /* 1 while the open camp is a trading post */
uint8_t g_travel_camp;       /* camps opened this trip (reach order) */
uint8_t g_travel_broken;     /* gear slots broken to 0% this trip
                              * (TRAVEL_BROKEN_* bits, set by tb_wear_step,
                              * consumed by the broke popup) */

/* Staged table rows: copied from bank 14 on stage, read by logic
 * and render from WRAM (never map a ROM window around a render).
 * Non-static so the banked paint/logic bodies read them straight from WRAM. */
TravelRoute s_route;
TravelEvent s_event;
TravelEventFail s_event_fail;
/* Active journey strip staging (bank-14 tables -> WRAM at load). */
uint8_t g_travel_strip_cells[32];
uint8_t g_travel_strip_pals[32];
uint8_t g_travel_strip_ramps[24];
uint8_t g_travel_strip_valid;

static void travel_arrive(Game *g);
static void travel_return_origin(Game *g);
static void travel_reach_marker(Game *g);
void travel_abandon(Game *g);
static void travel_clear_state(void);
static void travel_show_msg(Game *g, uint8_t msg, uint8_t sfx);
static void travel_cycle_choice(Game *g, uint8_t max, uint8_t down);
static void travel_stage_pick(Game *g, uint8_t force);

/* Bank-17 bodies referenced fixed-side (src/game/travel_logic_banked.c). */
void travel_arrive_settle_banked(void);
void travel_burn_banked(void);
void travel_clear_state_banked(void);
void travel_cycle_choice_banked(void);
void travel_dawn_banked(void);
void travel_faint_stage_banked(void);
void travel_markers_gen_banked(void);
void travel_menu_update_banked(void);
void travel_night_update_banked(void);
void travel_press_tick_banked(void);
void travel_resolve_help_banked(void);
void travel_restore_dungeon_banked(void);
void travel_wrap_dawn_banked(void);
/* Bank-16 board update/paint and bank-17 preview/seed bodies are
 * declared in travel.h; no local duplicates (one declaration per body). */

/* banked_copy() takes a uint8_t byte count; fail the build loudly if any
 * staged chunk ever grows past 255 bytes. */
typedef char travel_methods_max_is_2[TRAVEL_METHODS_MAX == 2 ? 1 : -1];
typedef char travel_method_fits_banked_copy[sizeof(TravelMethod) <= 255 ? 1 : -1];
typedef char travel_event_fits_banked_copy[sizeof(TravelEvent) <= 255 ? 1 : -1];
typedef char travel_event_fail_fits_banked_copy[sizeof(TravelEventFail) <= 255 ? 1 : -1];
typedef char travel_route_head_fits_banked_copy[offsetof(TravelRoute, methods) <= 255 ? 1 : -1];
typedef char travel_wxmod_fits_banked_copy[sizeof(TravelWxMod) <= 255 ? 1 : -1];

static const TravelMethod *travel_method_ptr(uint8_t idx)
{
    return (idx == 0) ? &s_route.methods[0] : &s_route.methods[1];
}

static void travel_load_route(uint8_t route)
{
    /* Constant method indices avoid variable-stride multiplies in fixed bank.
     * TravelRoute is 508 B (> 255 B uint8_t limit of banked_copy), so stage
     * header + each method slot + the trailing quartermaster bitmask
     * separately (all checked <= 255 above).
     * Strip staging also lives here (not in the bank-14 chrome loader):
     * bank 14 is table-full, and the fixed bank has room.  Stride and
     * offsets come from the struct (sizeof/offsetof), never magic
     * numbers; the walk is pure addition, never * (AGENTS.md 52.18). */
    banked_copy(14, (uint8_t *)&s_route,
                (const uint8_t *)&g_travel_routes[route],
                (uint8_t)offsetof(TravelRoute, methods));
    banked_copy(14, (uint8_t *)&s_route.methods[0],
                (const uint8_t *)&g_travel_routes[route].methods[0],
                (uint8_t)sizeof(TravelMethod));
    banked_copy(14, (uint8_t *)&s_route.methods[1],
                (const uint8_t *)&g_travel_routes[route].methods[1],
                (uint8_t)sizeof(TravelMethod));
    /* Quartermaster bitmask + indicative days + marker range live
     * past the methods array: stage them on their own (5 bytes, no
     * offset shift for anything else). */
    banked_copy(14, (uint8_t *)&s_route.camp_merchants,
                (const uint8_t *)&g_travel_routes[route].camp_merchants,
                (uint8_t)(sizeof(s_route.camp_merchants) +
                          sizeof(s_route.est_days) +
                          sizeof(s_route.marker_min) +
                          sizeof(s_route.marker_max)));
    /* Stage the active route's strip cells/pals/ramps in bank 14. */
    g_bk_call_bank = 14;
    g_bk_call_target = (uint16_t)&travel_stage_strip_banked;
    g_bk_byte_a = route;
    banked_call_run();
}

static void travel_load_event(uint8_t event)
{
    banked_copy(14, (uint8_t *)&s_event,
                (const uint8_t *)&g_travel_events[event],
                (uint8_t)sizeof(TravelEvent));
    banked_copy(14, (uint8_t *)&s_event_fail,
                (const uint8_t *)&g_travel_event_fails[event],
                (uint8_t)sizeof(TravelEventFail));
}

/* Start a route already staged into s_route with the chosen method.
 * Paid instant methods deduct and arrive at once (no steps, no events,
 * no days); foot methods seed the journey stream and roll road markers. */
static void travel_start_loaded(uint8_t route, uint8_t method)
{
    const TravelMethod *m;
    int16_t gold;
    Game *g;
    uint8_t from_board;
    uint16_t saved_wx;
    if (method >= s_route.method_count) method = 0;
    m = travel_method_ptr(method);
    g = &g_game;
    gold = currency_get(&g->state, CURRENCY_ID_GOLD);
    if (gold < m->cost_gold) return;
    /* Under-provisioned walkers never leave (board already blocks this;
     * backstop abandons board state cleanly before showing dialogue). */
    if (m->steps > 0 &&
        game_variable_get(&g->state, VARIABLE_ID_PROVISIONS) <
        (int16_t)TRAVEL_MIN_PROVISIONS) {
        travel_abandon(g);
        dialogue_start_def(&g->dialogue,
                           (DialogueId)DIALOGUE_ID_TRAVEL_UNPREPARED);
        audio_play_sfx(SFX_BACK);
        screen_change(g, SCREEN_DIALOGUE);
        return;
    }
    if (m->cost_gold > 0) {
        currency_add(&g->state, CURRENCY_ID_GOLD,
                     (int16_t)(0 - m->cost_gold));
    }
    audio_play_sfx(SFX_CONFIRM);
    /* Board GO (supply still set) preserves the board's weather stream
     * across travel_clear_state() so the marched days match NEXT 1:1. */
    from_board = g_travel_supply;
    saved_wx = g_travel_wxrng;
    g_travel_route = route;
    g_travel_method = method;
    g_travel_choice = 0;
    g_travel_supply = 0;
    /* Faints may send the hero back here (origin return / capture
     * escape), so pin the start before the counters reset. */
    g_travel_origin_scene = g->state.scene.scene_id;
    g_travel_origin_x = g->state.scene.player_x;
    g_travel_origin_y = g->state.scene.player_y;
    travel_clear_state();
    if (from_board) {
        g_travel_wxrng = saved_wx;
    }
    if (m->steps == 0) {
        travel_arrive(g);
        return;
    }
    /* Markers, not days: total/left count step markers to the
     * destination (the voyage board's DAYS preview names the same
     * number).  Boots shave each rolled marker inside dawn, not the
     * trip total. */
    g_travel_total = m->steps;
    g_travel_left = m->steps;
    /* Always seed the travel stream from the shared RNG (nonzero
     * guards fixed point) so camp rolls keep playthrough entropy;
     * markers_gen skips re-seeding g_travel_wxrng when from_board != 0
     * so the weather forecast stays continuous. */
    g_travel_rng = rng_next();
    if (!g_travel_rng) g_travel_rng = 0xACE1;
    /* markers_gen seeds the weather stream (board continuity) and
     * schedules ruins + strip dots; dawn rolls day 1 (weather +
     * marker distance).  The opening dawn marches straight off
     * (no morning menu on day 1); every later dawn opens it. */
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_markers_gen_banked;
    g_bk_byte_a = from_board;
    banked_call_run();
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_dawn_banked;
    g_bk_byte_a = 1;
    banked_call_run();
    g_travel_msg = TRAVEL_MSG_NONE;
    g_travel_active = 1;
    screen_change(g, SCREEN_JOURNEY);
    /* Board -> journey stays on SCREEN_JOURNEY, so screen_change is a
     * no-op and the render cache still names the board: force the
     * full journey first-entry init (chrome stream, CRAM, OAM restore,
     * strip load) instead of a same-screen repaint over board text.
     * From dialogue/overworld this only re-seeds the entry path. */
    g->render_cache.valid = false;
    g->render_cache.prev_screen = SCREEN_OVERWORLD;
}

/* Start a route (event-executor hook, content.h): pick first free method. */
void travel_start(uint8_t route)
{
    uint8_t i;
    uint8_t count;
    uint8_t method;
    banked_copy(14, &count, &g_travel_route_count, 1);
    if (route >= count) return;
    travel_load_route(route);
    method = 0;
    for (i = 0; i < s_route.method_count; i++) {
        if (travel_method_ptr(i)->cost_gold == 0) {
            method = i;
            break;
        }
    }
    travel_start_loaded(route, method);
}

bool game_travel_active(void)
{
    return g_travel_active != 0;
}

static void travel_burn(Game *g, uint8_t n, uint8_t step_mode)
{
    if (!g || (n == 0 && !step_mode)) return;
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_burn_banked;
    g_bk_byte_a = n;
    g_bk_byte_b = step_mode;
    banked_call_run();
}

/* Open the voyage board for a route (event-executor hook, content.h).
 * Stages the route, defaults the preview to WALK, seeds the weather
 * stream deterministically in bank 17, and switches to SCREEN_JOURNEY.
 * The board owns provisioning/gear/GO; the merchant NPC only talks. */
void travel_open_supply(uint8_t route)
{
    uint8_t count;
    banked_copy(14, &count, &g_travel_route_count, 1);
    if (route >= count) return;
    travel_load_route(route);
    g_travel_route = route;
    g_travel_method = 1;
    if (g_travel_method >= s_route.method_count) g_travel_method = 0;
    g_travel_supply = 1;
    travel_clear_state();
    g_travel_choice = g_travel_method;
    /* Deterministic board weather seed (bank 17, no shared-RNG draw):
     * the previewed forecast replays identically until the hero moves
     * or a day burns, and GO continues g_travel_wxrng 1:1. */
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_board_seed_banked;
    banked_call_run();
    g_travel_active = 1;
    screen_change(&g_game, SCREEN_JOURNEY);
}

/* Back out of supply shop to the overworld. */
static void travel_exit_to_overworld(Game *g)
{
    if (!g) return;
    travel_abandon(g);
    audio_play_sfx(SFX_BACK);
    screen_change(g, SCREEN_OVERWORLD);
}

/* Voyage-board update (bank-16 body): all board input runs there
 * (same bank as the buy bodies, so no cross-bank calls); the fixed
 * side only acts on START (go) and EXIT (back out).  Buys, cursor
 * moves, and messages never leave the banked body. */
static void travel_update_plan(Game *g)
{
    if (!g) return;
    g_bk_call_bank = 16;
    g_bk_call_target = (uint16_t)&travel_plan_update_banked;
    banked_call_run();
    if (g_bk_byte_a == TRAVEL_PLAN_RES_START) {
        travel_start_loaded(g_travel_route, g_bk_byte_b);
    } else if (g_bk_byte_a == TRAVEL_PLAN_RES_EXIT) {
        travel_exit_to_overworld(g);
    }
}

/* Shared journey landing: drop travel state, switch to OVERWORLD BEFORE
 * scene_load (so instant arrival from signpost dialogue preserves
 * rc->prev_map_id and forces a full transition + tileset reload), load
 * destination scene, and start its music. */
static void travel_land(Game *g, uint8_t scene, uint8_t x, uint8_t y,
                        uint8_t fallback_music)
{
    const SceneDefinition *def;
    travel_abandon(g);
    screen_change(g, SCREEN_OVERWORLD);
    scene_load(g, scene, x, y);
    def = scene_definition_for_map(g->world.map_id);
    audio_play_music(def ? def->music : (MusicTrack)fallback_music);
}

/* Arrive: load the route destination, stop travel, switch back to
 * OVERWORLD on the same frame.  Broken kit diverts first: if the wear
 * step removed anything this trip, the destination waits behind the
 * broke popup (same message-view machinery as every other road
 * message) and dismissing it lands.  Faint always wins over breakage:
 * every caller checks faint first. */
static void travel_arrive(Game *g)
{
    if (!g) return;
    /* Trip tally settles once, at the destination: the counted days
     * come off the global Convergence countdown (floored at zero;
     * hitting zero arms the Lord's arrival). */
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_arrive_settle_banked;
    banked_call_run();
    if (g_travel_broken != 0) {
        /* The trip is over (shortcut arrivals land here with steps
         * left): zero the counter so dismissing the popup resumes
         * into an immediate arrival, then stage the message. */
        g_travel_left = 0;
        travel_show_msg(g, TRAVEL_MSG_BROKE, SFX_BACK);
        return;
    }
    travel_land(g, s_route.dest_scene, s_route.dest_x, s_route.dest_y,
                (uint8_t)MUSIC_OVERWORLD);
}

/* Drop the whole journey (arrival / cancel / load / faint outcome). */
void travel_abandon(Game *g)
{
    (void)g;
    g_travel_active = 0;
    g_travel_method = 0xFF;
    g_travel_supply = 0;
    travel_clear_state();
}

/* Faint outcome: back at the starting point in bad shape (HP and
 * cards were staged by travel_do_faint; the journey ends here). */
static void travel_return_origin(Game *g)
{
    if (!g) return;
    travel_land(g, g_travel_origin_scene, g_travel_origin_x, g_travel_origin_y,
                (uint8_t)MUSIC_OVERWORLD);
}

/* Captured by kobolds: full health, all cards kept, wake in the camp
 * (escape south to the field).  Battle defeat while travelling lands
 * here too -- never a game over on the road. */
void travel_capture(Game *g)
{
    uint8_t spawn_x;
    uint8_t spawn_y;
    if (!g) return;
    g->state.party.members[0].hp = g->state.party.members[0].max_hp;
    g->world.player.hp = g->state.party.members[0].max_hp;
    /* scene_spawn stages the camp's compiled spawn into g_bk_byte_b/c
     * (x/y), which travel_land passes to scene_load -- no hardcoded
     * coordinates (the level owns its spawn).  Copy out first
     * (AGENTS.md 52.31): travel_land runs travel_abandon/scene_load. */
    scene_spawn(MAP_ACT2_KOBOLD_CAMP);
    spawn_x = g_bk_byte_b;
    spawn_y = g_bk_byte_c;
    travel_land(g, SCENE_ACT2_KOBOLD_CAMP, spawn_x, spawn_y,
                (uint8_t)MUSIC_DESOLATE);
}

bool travel_hero_dead(const Game *g)
{
    return g->state.party.members[0].hp == 0;
}

/* Robbery weight bound (no uint8 overflow by construction): the deck
 * holds at most MAX_DECK_CARDS (20) cards and every card weighs at
 * most 10 (power 0; mythril power 9 weighs 1), so the summed total
 * and the running accumulator stay under 200 < 255.  The typedef
 * below fails the build loudly if either limit ever grows. */
typedef char travel_rob_weight_fits_u8[(MAX_DECK_CARDS * 10 <= 255) ? 1 : -1];

/* Robbery weight for one card: the weaker the card, the more likely
 * the kobolds pocket it (power is the card's numerical value, 0..9:
 * weight 10..1, so mythril is ten times safer than a free card).
 * Unknown ids weigh 0 (never picked). */
static uint8_t travel_card_value(CardId id)
{
    const CardDefinition *def;
    uint8_t power;
    if (id == CARD_NONE) return 0;
    def = card_get_def(id);
    if (!def) return 0;
    power = def->power;
    if (power >= 9) return 1;
    return (uint8_t)(10 - power);
}

/* True when id was already robbed this faint (one copy per id). */
static bool travel_card_taken(const CardId *taken, uint8_t n, CardId id)
{
    uint8_t i;
    for (i = 0; i < n; i++) {
        if (taken[i] == id) return true;
    }
    return false;
}

/* Rob a few cards: up to TRAVEL_FAINT_ROB_COUNT distinct identities
 * (one copy each), value-weighted (weak cards go first), each leaving
 * the deck and the collection (never below DECK_MIN_CARDS).  Distinct
 * ids, not distinct copies: a second copy of an already-robbed id is
 * never taken twice in one faint. */
static void travel_rob_cards(Game *g)
{
    CardId taken[TRAVEL_FAINT_ROB_COUNT];
    uint8_t taken_n;
    uint8_t n;
    uint8_t i;
    uint8_t r;
    uint8_t mask;
    uint8_t total;
    uint8_t w;
    uint8_t acc;
    uint8_t count;
    CardId id;
    if (!g) return;
    taken_n = 0;
    for (n = 0; n < TRAVEL_FAINT_ROB_COUNT; n++) {
        count = g->state.cards.deck.count;
        if (count <= DECK_MIN_CARDS) break;
        total = 0;
        for (i = 0; i < count; i++) {
            id = g->state.cards.deck.cards[i];
            if (travel_card_taken(taken, taken_n, id)) continue;
            total = (uint8_t)(total + travel_card_value(id));
        }
        if (total == 0) break;
        mask = 1;
        while (mask < (uint8_t)(total - 1)) {
            mask = (uint8_t)((mask << 1) | 1);
        }
        do {
            r = (uint8_t)((uint8_t)rng_next() & mask);
        } while (r >= total);
        acc = 0;
        id = CARD_NONE;
        for (i = 0; i < count; i++) {
            if (travel_card_taken(taken, taken_n,
                                 g->state.cards.deck.cards[i])) {
                continue;
            }
            w = travel_card_value(g->state.cards.deck.cards[i]);
            if (r < (uint8_t)(acc + w)) {
                id = g->state.cards.deck.cards[i];
                break;
            }
            acc = (uint8_t)(acc + w);
        }
        if (id == CARD_NONE) break;
        if (!deck_remove_card(&g->state.cards, id)) break;
        deck_collection_remove(&g->state.cards, id, 1);
        taken[taken_n++] = id;
    }
}

/* The road never kills: faint instead of a game over.  Rolls the
 * 5/45/35/15 outcome on one travel-stream byte, stages the HP/card
 * result at once, and parks the scene move behind the message's [A]
 * (travel_faint_apply). */
void travel_do_faint(Game *g)
{
    uint8_t r;
    if (!g) return;
    r = (uint8_t)rng_next();
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_faint_stage_banked;
    g_bk_byte_a = r;
    banked_call_run();
    if (g_travel_faint == TRAVEL_FAINT_ROBBED) {
        travel_rob_cards(g);
    }
    travel_show_msg(g, TRAVEL_MSG_FAINTED, SFX_BACK);
}

/* Apply the parked faint outcome ([A] on the faint message): safe and
 * robbed finish the journey at the destination, origin walks back to
 * the start, capture wakes in the kobold camp (escape south). */
static void travel_faint_apply(Game *g)
{
    uint8_t f;
    if (!g) return;
    f = g_travel_faint;
    g_travel_faint = TRAVEL_FAINT_NONE;
    g_travel_msg = TRAVEL_MSG_NONE;
    if (f == TRAVEL_FAINT_NONE) return;
    if (f == TRAVEL_FAINT_SAFE || f == TRAVEL_FAINT_ROBBED) {
        travel_arrive(g);
    } else if (f == TRAVEL_FAINT_ORIGIN) {
        travel_return_origin(g);
    } else {
        travel_capture(g);
    }
}

/* Any road death -- starve_prov_every turns at zero provisions, event
 * hurt, camp mishap, victory-day toll -- faints.  True when a faint
 * started (the caller must return without further processing). */
static bool travel_check_faint(Game *g)
{
    uint8_t every;
    if (!g) return false;
    every = s_route.starve_prov_every;
    if (every == 0) every = 2;
    if (g_travel_noprov >= every || travel_hero_dead(g)) {
        travel_do_faint(g);
        return true;
    }
    return false;
}

/* Launch the staged ambush as a solo battle (post-Convergence uses late_hp). */
static void travel_open_ambush(Game *g)
{
    uint8_t hp;
    if (!g) return;
    travel_load_event(g_travel_event);
    hp = (game_variable_get(&g->state, VARIABLE_ID_DAY) == 0)
        ? s_event.late_hp : s_event.enemy_hp;
    battle_start(&g->battle, s_event.enemy_name,
                 g->state.party.members[0].hp,
                 g->state.party.members[0].max_hp,
                 hp, hp,
                 &g->state.cards.deck, s_event.battle, 1);
    audio_play_music(MUSIC_BATTLE);
    screen_change(g, SCREEN_BATTLE);
}

/* Resolve the staged choice (thin fixed-bank wrapper over bank-11 body). */
static void travel_resolve_help(Game *g)
{
    uint8_t roll;
    uint8_t res;
    uint8_t sfx;
    if (!g) return;
    roll = (uint8_t)rng_next();
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_resolve_help_banked;
    g_bk_byte_a = roll;
    banked_call_run();
    res = g_bk_byte_a;
    sfx = g_bk_byte_c;
    if (res == TRAVEL_RES_FAINT) {
        /* Road hurt / day tolls faint (never a game over). */
        travel_do_faint(g);
        return;
    }
    if (res == TRAVEL_RES_ARRIVE) {
        travel_arrive(g);
        return;
    }
    if (res == TRAVEL_RES_BATTLE) {
        audio_play_sfx(SFX_CONFIRM);
        travel_open_ambush(g);
        return;
    }
    /* A choice whose burn leaves the party starving faints right away
     * instead of waiting for the next step's burn. */
    if (travel_check_faint(g)) {
        return;
    }
    travel_show_msg(g, g_travel_msg, sfx);
}

/* Clear transient journey counters (banked body: frees fixed-bank ROM). */
static void travel_clear_state(void)
{
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_clear_state_banked;
    banked_call_run();
}

/* Show a result line: stage the message, blip, repaint. */
static void travel_show_msg(Game *g, uint8_t msg, uint8_t sfx)
{
    g_travel_msg = msg;
    audio_play_sfx(sfx);
    g->render_cache.valid = false;
}

/* Cycle menu cursor 0..max with wrap (bank-11 body + SFX mailbox). */
static void travel_cycle_choice(Game *g, uint8_t max, uint8_t down)
{
    (void)g;
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_cycle_choice_banked;
    g_bk_byte_a = max;
    g_bk_byte_b = down;
    banked_call_run();
}

/* Marker reached by day: the final marker arrives, earlier ones
 * stage the safe-camp text (A continues into the camp decision menu:
 * STAY the night, HUNT or STUDY while the clock fits them, PROV on
 * trading posts).  The camp index (0-based, in reach order) looks up
 * the route's quartermaster bitmask. */
static void travel_reach_marker(Game *g)
{
    uint8_t idx;
    if (!g) return;
    if (g_travel_left <= 1) {
        travel_arrive(g);
        return;
    }
    g_travel_left--;
    g_travel_marching = 0;
    g_travel_march_tick = 0;
    g_travel_night = TRAVEL_NIGHT_NONE;
    g_travel_choice = TRAVEL_CAMP_SLEEP;
    g_travel_qty = 1;
    g_travel_shop_msg = TRAVEL_SHOP_MSG_NONE;
    g_travel_merchant = 0;
    /* Camp index (0-based, in reach order): event delays inflate
     * g_travel_left past the total, so count camps explicitly. */
    idx = g_travel_camp;
    if (g_travel_camp < 255) g_travel_camp++;
    if (idx < 16) {
        g_travel_merchant = (uint8_t)((s_route.camp_merchants & (uint16_t)(1u << idx)) != 0);
    }
    /* Hero-dot exactness is snapped bank-17 side (unified camp-menu
     * update): a B-mash on the final tick can cut the per-frame
     * spread short, and the fixed bank has no room to spare. */
    travel_show_msg(g, TRAVEL_MSG_CAMPED, SFX_CURSOR);
}

/* Nightfall past the day portion with no marker reached: stop the
 * march and open the night choice (press on through the dark at
 * high ambush risk, or make camp rough on the spot).  Never fires
 * while already pressing on (the night march owns ticks 17-23). */
/* SLEEP (safe at a marker camp, rough when night catches the march):
 * the bank-17 body burns the day (safe full heal, rough half rounded
 * down) and dawns the next day, unless an unlit rough camp ambushes
 * (then the day burns on victory, matching the old camp ambushes). */
/* Stage a road battle for a camp/morning ambush (the day burns on
 * victory).  Returns true when a battle staged (fixed returns at
 * once); false means the woods stayed quiet and the caller shows
 * its fallback message instead. */
static bool travel_stage_ambush(Game *g)
{
    uint8_t roll;
    if (!g) return false;
    roll = (uint8_t)rng_next();
    g_bk_call_bank = 14;
    g_bk_call_target = (uint16_t)&travel_starve_battle_banked;
    g_bk_byte_a = g_travel_method;
    g_bk_byte_b = roll;
    banked_call_run();
    if (g_bk_byte_a != TRAVEL_EVENT_NONE) {
        travel_stage_pick(g, g_bk_byte_a);
        return true;
    }
    return false;
}

/* Bake the active weather's interaction deltas into the staged event (bank 14). */
static void travel_apply_weather(void)
{
    g_bk_call_bank = 14;
    g_bk_call_target = (uint16_t)&travel_wx_apply_banked;
    banked_call_run();
}

/* Stage an event: force != NONE stages that id directly (hunt/starve
 * ambush); NONE weighted-samples the route's road-event pool for rare
 * between-checkpoint encounters, skipping weather-gated events the
 * current condition is not on (bank-14 body, next to its tables).
 * No admissible event: the march simply continues.  The open-road
 * roll below draws the shared RNG stream while the banked body
 * resamples from the travel RNG stream: a single-admissible pool is
 * fully deterministic, but which event stages on a live road couples
 * both streams (seeded tests pin the pool, not the roll). */
static void travel_stage_pick(Game *g, uint8_t force)
{
    uint8_t ev;
    ev = force;
    if (ev == TRAVEL_EVENT_NONE) {
        uint8_t r;
        /* Roll BEFORE staging (AGENTS.md 52.31): rng_next() is itself
         * a staged banked call and would clobber a staged target. */
        r = (uint8_t)rng_next();
        g_bk_call_bank = 14;
        g_bk_call_target = (uint16_t)&travel_pool_pick_banked;
        g_bk_byte_a = g_travel_method;
        g_bk_byte_b = r;
        banked_call_run();
        ev = g_bk_byte_a;
        if (ev == TRAVEL_EVENT_NONE) {
            g->render_cache.valid = false;
            return;
        }
    }
    g_travel_event = ev;
    travel_load_event(ev);
    travel_apply_weather();
    g_travel_choice = 0;
    g_travel_seen = 1;
    g_travel_msg = TRAVEL_MSG_NONE;
    audio_play_sfx(SFX_ALERT);
    g->render_cache.valid = false;
}

/* Consume the active white checkpoint once the player chooses an action
 * or continues past it. */
/* Advance one micro-step (1 clock tick): a shortcut-zeroed marker
 * resolves first; then the tick burns and the marker closes in.
 * Marker reached by day camps (or arrives); nightfall mid-leg opens
 * the night choice (press on at high ambush risk, or make camp
 * rough).  Otherwise the ruins offer and the contextual open-road
 * checks run (starving ambush, low-provision merchant, rare pool
 * event). */
static void travel_advance(Game *g)
{
    const TravelMethod *m;
    uint16_t roll;
    uint8_t dayticks;
    if (!g) return;
    if (g_travel_mdist == 0) {
        travel_reach_marker(g);
        return;
    }
    if (g_travel_tick < 255) g_travel_tick++;
    if (g_travel_mdist > 0) g_travel_mdist--;
    if (g_travel_mdist == 0) {
        travel_reach_marker(g);
        return;
    }
    if (g_travel_tick >= 24) {
        /* Marched the whole clock round (pressing on through the
         * night): the wrap body burns the night, dawns, and reports. */
        g_bk_call_bank = 17;
        g_bk_call_target = (uint16_t)&travel_wrap_dawn_banked;
        banked_call_run();
        if (g_bk_byte_a == TRAVEL_WRAPUI_FAINT) {
            travel_check_faint(g);
            return;
        }
        travel_show_msg(g, TRAVEL_MSG_WAKE, SFX_CONFIRM);
        return;
    }
    if (g_travel_night == TRAVEL_NIGHT_PRESS) {
        /* Pressing on: a banked high ambush roll per night tick; a
         * hit stages a road battle, quiet woods fall through. */
        g_bk_call_bank = 17;
        g_bk_call_target = (uint16_t)&travel_press_tick_banked;
        banked_call_run();
        if (g_bk_byte_a != 0 && travel_stage_ambush(g)) {
            return;
        }
    } else {
        /* Nightfall past the day portion with no marker reached:
         * stop and choose (press on, or make camp rough). */
        dayticks = (g_travel_weather == TRAVEL_WEATHER_SNOW)
            ? TRAVEL_SNOW_DAY_TICKS : TRAVEL_DAY_TICKS;
        if (g_travel_tick > dayticks) {
            g_travel_night = TRAVEL_NIGHT_OPEN;
            g_travel_marching = 0;
            g_travel_march_tick = 0;
            g_travel_choice = TRAVEL_NIGHTOPT_PRESS;
            audio_play_sfx(SFX_ALERT);
            g->render_cache.valid = false;
            return;
        }
    }
    if (g_travel_ruins_step != 0 && g_travel_left == 1 &&
        TRAVEL_EVENT_RUINS_SIGHT != TRAVEL_EVENT_NONE) {
        g_travel_ruins_step = 0;
        travel_stage_pick(g, TRAVEL_EVENT_RUINS_SIGHT);
        return;
    }
    m = travel_method_ptr(g_travel_method);
    /* Eagle-dungeon ruins sighting runs on the open road (never hijacking a
     * camp menu); the g_travel_left == 1 guard above ensures it still
     * fires before arrival if every leg reaches a camp first. */
    if (g_travel_ruins_step != 0 && g_travel_left <= g_travel_ruins_step &&
        TRAVEL_EVENT_RUINS_SIGHT != TRAVEL_EVENT_NONE) {
        g_travel_ruins_step = 0;
        travel_stage_pick(g, TRAVEL_EVENT_RUINS_SIGHT);
        return;
    }
    roll = rng_next();
    /* Contextual open-road checks (per micro-step tick):
     * 1. Starving slightly raises ambush odds (~5.5%/tick, only
     *    reachable at zero provisions).
     * 2. Running low on provisions boosts odds of a traveling merchant
     *    selling supplies (~9.4%/tick when prov <= 6 and affordable).
     * 3. Otherwise roll the route's biome-specific rare pool event. */
    {
        int16_t prov = game_variable_get(&g->state, VARIABLE_ID_PROVISIONS);
        uint8_t hi = (uint8_t)(roll >> 8);
        if (prov <= 0 && hi < TRAVEL_STARVE_AMBUSH_CHANCE) {
            g_bk_call_bank = 14;
            g_bk_call_target = (uint16_t)&travel_starve_battle_banked;
            g_bk_byte_a = g_travel_method;
            g_bk_byte_b = (uint8_t)roll;
            banked_call_run();
            if (g_bk_byte_a != TRAVEL_EVENT_NONE) {
                travel_stage_pick(g, g_bk_byte_a);
                return;
            }
        }
        if (prov <= TRAVEL_MERCHANT_LOW_PROV &&
            TRAVEL_EVENT_SUPPLY_MERCHANT != TRAVEL_EVENT_NONE &&
            currency_get(&g->state, CURRENCY_ID_GOLD) >= 6 &&
            hi >= (uint8_t)(256u - TRAVEL_MERCHANT_CHANCE)) {
            travel_stage_pick(g, TRAVEL_EVENT_SUPPLY_MERCHANT);
            return;
        }
    }
    /* Rare random travel event. */
    if (m->pool_count > 0 && (uint8_t)roll < m->frequency) {
        travel_stage_pick(g, TRAVEL_EVENT_NONE);
        return;
    }
    g->render_cache.valid = false;
}

/* Resolve the staged ruins choice. */
static void travel_resolve_ruins(Game *g, uint8_t explore)
{
    if (!g) return;
    g_travel_failed = 0;
    if (explore) {
        g_travel_msg = TRAVEL_MSG_NONE;
        g_travel_event = TRAVEL_EVENT_NONE;
        g_travel_choice = 0;
        g_travel_in_ruins = 1;
        audio_play_sfx(SFX_CONFIRM);
        scene_load(g, SCENE_DUNGEON_EAGLE_ROOM_1, 7, 9);
        audio_play_music(MUSIC_UNDERGROUND);
        screen_change(g, SCREEN_OVERWORLD);
        return;
    }
    travel_show_msg(g, TRAVEL_MSG_IGNORED, SFX_CONFIRM);
}

/* Leave the Eagle dungeon back to the journey (defeating the boss burns 1 day;
 * leaving without killing the boss restores the dungeon). */
void travel_resume_from_ruins(Game *g)
{
    uint8_t fainted = 0;
    if (!g) return;
    if (!g_travel_active) {
        travel_land(g, SCENE_ACT2_FIELD, 5, 7, (uint8_t)MUSIC_OVERWORLD);
        return;
    }
    if (game_flag_is_set(&g->state, (FlagId)STORY_FLAG_ID_EAGLE_BOSS_DEFEATED)) {
        travel_burn(g, 1, 0);
        fainted = travel_check_faint(g);
    } else {
        g_bk_call_bank = 17;
        g_bk_call_target = (uint16_t)&travel_restore_dungeon_banked;
        banked_call_run();
    }
    g_travel_in_ruins = 0;
    g_travel_event = TRAVEL_EVENT_NONE;
    g_travel_choice = 0;
    g_travel_failed = 0;
    g_travel_marching = 1;
    g_travel_march_tick = 0;
    if (!fainted) {
        g_travel_msg = TRAVEL_MSG_NONE;
        audio_play_sfx(SFX_CONFIRM);
        audio_play_music(MUSIC_OVERWORLD);
    }
    screen_change(g, SCREEN_JOURNEY);
}

bool game_travel_in_ruins(void)
{
    return g_travel_in_ruins != 0;
}

static void travel_update_event(Game *g)
{
    if (s_event.kind == TRAVEL_EVENT_BATTLE) {
        if (input_pressed(INPUT_A) || input_pressed(INPUT_START)) {
            audio_play_sfx(SFX_CONFIRM);
            travel_open_ambush(g);
        }
        return;
    }
    if (input_pressed(INPUT_UP) || input_pressed(INPUT_LEFT)) {
        travel_cycle_choice(g, 1, 0);
        return;
    }
    if (input_pressed(INPUT_DOWN) || input_pressed(INPUT_RIGHT)) {
        travel_cycle_choice(g, 1, 1);
        return;
    }
    if (input_pressed(INPUT_A) || input_pressed(INPUT_START)) {
        if (s_event.kind == TRAVEL_EVENT_RUINS) {
            travel_resolve_ruins(g, (uint8_t)(g_travel_choice == 0));
        } else {
            travel_resolve_help(g);
        }
    }
}

void travel_update(Game *g)
{
    uint8_t step_frames;
    if (!g) return;
    if (!g_travel_active) {
        screen_change(g, SCREEN_OVERWORLD);
        return;
    }
    /* Starving warning blink: repaint only when the 16-frame blink phase
     * actually toggles (avoids redundant 60 Hz full repaints while starving). */
    if (!g_travel_supply && g_travel_warn && (((uint8_t)g->frame & 15u) == 0)) {
        g_travel_warn = 0;
        g->render_cache.valid = false;
    }
    if (g_travel_supply) {
        travel_update_plan(g);
        return;
    }
    if (g_travel_msg != TRAVEL_MSG_NONE) {
        if (input_pressed(INPUT_A) || input_pressed(INPUT_START)) {
            if (g_travel_msg == TRAVEL_MSG_FAINTED) {
                travel_faint_apply(g);
                return;
            }
            if (g_travel_msg == TRAVEL_MSG_BROKE) {
                g_travel_broken = 0;
                travel_arrive(g);
                return;
            }
            if (g_travel_msg == TRAVEL_MSG_CAMPED) {
                /* Safe camp reached: the SLEEP/PROV camp menu is
                 * already staged (reach set it up); just clear. */
                g_travel_event = TRAVEL_EVENT_NONE;
                g_travel_choice = TRAVEL_CAMP_SLEEP;
                g_travel_failed = 0;
                travel_show_msg(g, TRAVEL_MSG_NONE, SFX_CONFIRM);
                return;
            }
            /* WAKE dismisses through the generic path below (dawn
             * opened the morning menu, which holds the march). */
            g_travel_event = TRAVEL_EVENT_NONE;
            g_travel_choice = 0;
            g_travel_failed = 0;
            /* Dismissed results resume marching everywhere except the
             * menus, which hold until MARCH/B walks: the morning menu
             * (morning latch), and the marker-camp decision menu (its
             * HUNT/STUDY results report while stopped). */
            g_travel_marching = (uint8_t)(g_travel_morning == 0 &&
                g_travel_msg != TRAVEL_MSG_HUNTED &&
                g_travel_msg != TRAVEL_MSG_STUDIED);
            g_travel_march_tick = 0;
            travel_show_msg(g, TRAVEL_MSG_NONE, SFX_CONFIRM);
        }
        return;
    }
    if (g_travel_event != TRAVEL_EVENT_NONE) {
        travel_update_event(g);
        return;
    }
    /* Auto-marching toward the marker: hero walks automatically at
     * TRAVEL_MARCH_FRAMES per micro-step (1 tick each).  B nudges
     * immediately without waiting out the frame cadence. */
    if (g_travel_marching) {
        if (input_pressed(INPUT_B)) {
            g_travel_march_tick = 0;
            travel_advance(g);
            return;
        }
        step_frames = TRAVEL_MARCH_FRAMES;
        if (++g_travel_march_tick >= step_frames) {
            g_travel_march_tick = 0;
            travel_advance(g);
        }
        return;
    }
    /* Dawn, camp, and night menus (one shared fixed tail): the
     * morning HUNT/STUDY/SLEEP/MARCH chrome buttons, the camp STAY/
     * HUNT/STUDY/PROV decision rows, and the night PRESS ON / MAKE
     * CAMP choice each run a bank-17 input body; sleeps (and PRESS)
     * resolve fully inline bank-side (WAKE stages on a dawn).  Fixed
     * side handles only the bank-16 quantity/buy bodies, AMBUSH
     * staging, and the shared faint-check + sfx tail.  B anywhere
     * confirms the safe choice (MARCH out of dawn, SLEEP at camp,
     * CAMP at night). */
    {
        uint8_t res;
        uint8_t aux;
        uint8_t sfx;
        g_bk_call_bank = 17;
        if (g_travel_night == TRAVEL_NIGHT_OPEN) {
            g_bk_call_target = (uint16_t)&travel_night_update_banked;
        } else {
            g_bk_call_target = (uint16_t)&travel_menu_update_banked;
        }
        banked_call_run();
        res = g_bk_byte_a;
        aux = g_bk_byte_b;
        sfx = g_bk_byte_c;
        if (res == TRAVEL_MENUUI_NONE || res == TRAVEL_MENUUI_MARCH) {
            return;
        }
        if (res == TRAVEL_MENUUI_QTY) {
            g_bk_call_bank = 16;
            g_bk_call_target = (uint16_t)&travel_supply_qty_banked;
            g_bk_byte_a = aux;
            banked_call_run();
            return;
        }
        if (res == TRAVEL_MENUUI_BUY) {
            g_bk_call_bank = 16;
            g_bk_call_target = (uint16_t)&travel_supply_buy_banked;
            banked_call_run();
            return;
        }
        if (res == TRAVEL_MENUUI_AMBUSH) {
            if (travel_stage_ambush(g)) {
                return;
            }
            g_travel_amount = 0;
            g_travel_extra = 0;
            travel_show_msg(g, TRAVEL_MSG_HUNT_HURT, SFX_BACK);
            return;
        }
        if (res == TRAVEL_MENUUI_SLEEP_AMBUSH) {
            if (travel_stage_ambush(g)) {
                return;
            }
            g_travel_amount = 0;
            g_travel_extra = 0;
            travel_show_msg(g, TRAVEL_MSG_WAKE, SFX_BACK);
            return;
        }
        if (travel_check_faint(g)) {
            return;
        }
        audio_play_sfx(sfx);
        g->render_cache.valid = false;
        return;
    }
}

/* Victory hook (game_screen_after_victory): pays loot, burns victory
 * days, restores road music, and stages the loot line.  A day's toll
 * that empties the belly or drops the hero faints here, so the faint
 * never lags a day behind the victory. */
void travel_on_victory(void)
{
    travel_load_event(g_travel_event);
    currency_add(&g_game.state, CURRENCY_ID_GOLD, s_event.victory_gold);
    if (s_event.victory_provisions > 0) {
        game_variable_add(&g_game.state, VARIABLE_ID_PROVISIONS,
                          (int16_t)s_event.victory_provisions);
    }
    travel_burn(&g_game, s_event.victory_days, 0);
    if (travel_check_faint(&g_game)) {
        return;
    }
    audio_play_music(MUSIC_OVERWORLD);
    g_travel_failed = 0;
    g_travel_msg = TRAVEL_MSG_WON;
}
