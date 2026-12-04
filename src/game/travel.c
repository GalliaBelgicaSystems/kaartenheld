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
uint8_t g_travel_total;
uint8_t g_travel_left;
uint8_t g_travel_event;
uint8_t g_travel_choice;
uint8_t g_travel_qty;        /* supply-shop quantity selector (1..99, BSS zero) */
uint8_t g_travel_shop_msg;   /* supply-shop message (TRAVEL_SHOP_MSG_*, BSS zero) */
uint8_t g_travel_msg;
uint8_t g_travel_wrate;      /* effective provisions/day for the HUD row (BSS zero) */

/* Shared paint scratch (one set for the bank-13 journey paint and the
 * bank-8 supply paint: the fixed dispatch runs exactly one per frame). */
char g_tp_line[21];
uint8_t g_tp_row_used[18];
uint8_t g_tp_n;
volatile uint8_t *g_tp_dst;
char *g_tp_buf;
uint8_t g_travel_seen;
uint8_t g_travel_in_ruins;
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
uint8_t g_travel_mpos[TRAVEL_MARKERS_MAX];
uint8_t g_travel_mthr[TRAVEL_MARKERS_MAX];
uint8_t g_travel_mcount;
uint8_t g_travel_mdone;
uint8_t g_travel_mpending;
uint8_t g_travel_warn;       /* starving-blink repaint request (paint-armed) */
uint8_t g_travel_marching;   /* 1 = auto-marching to next checkpoint */
uint8_t g_travel_march_tick; /* frame counter between auto-march steps */
uint8_t g_travel_slow;       /* 1 = slowed until next checkpoint */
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
void travel_abandon(Game *g);
static void travel_clear_state(void);
static void travel_marker_done(void);
static void travel_show_msg(Game *g, uint8_t msg, uint8_t sfx);
static void travel_cycle_choice(Game *g, uint8_t max, uint8_t down);
static void travel_stage_pick(Game *g, uint8_t force);
static void travel_enter_ruins(Game *g);

/* Bank-11 logic bodies (src/game/travel_logic_banked.c). */
void travel_burn_banked(void);
void travel_camp_banked(void);
void travel_resolve_help_banked(void);
void travel_markers_gen_banked(void);
void travel_marker_step_banked(void);
void travel_clear_state_banked(void);
void travel_cycle_choice_banked(void);
void travel_boots_shave_banked(void);
/* Supply bodies (bank 8, src/game/travel_supply_banked.c) and the
 * forecast peek (bank 11) are declared in travel.h; no local
 * duplicates (one declaration per body). */

/* Bank-11 signpost picker reset (src/game/signpost_nav_banked.c). */
void signpost_nav_reset_banked(void);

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
    /* Stage the active route's strip cells/pals/ramps for the bank-13
     * journey paint (WRAM staging, read straight from WRAM -- never map
     * a ROM window around a render).  Addition-walked struct stride
     * (sizeof/offsetof, never magic numbers), no multiplies. */
    {
        const uint8_t *src;
        uint8_t i;
        uint8_t art_count;
        banked_copy(14, &art_count, &travel_art_strip_count, 1);
        if (route >= art_count) {
            for (i = 0; i < 32; i++) {
                g_travel_strip_cells[i] = 0;
                g_travel_strip_pals[i] = 0;
            }
            for (i = 0; i < 24; i++) {
                g_travel_strip_ramps[i] = 0;
            }
            g_travel_strip_valid = 0;
        } else {
            src = (const uint8_t *)&travel_art_strips[0];
            for (i = 0; i < route; i++) {
                src = &src[sizeof(TravelArtStrip)];
            }
            banked_copy(14, g_travel_strip_cells,
                        &src[offsetof(TravelArtStrip, cells)], 32);
            banked_copy(14, g_travel_strip_pals,
                        &src[offsetof(TravelArtStrip, pals)], 32);
            banked_copy(14, g_travel_strip_ramps,
                        &src[offsetof(TravelArtStrip, ramps)], 24);
            g_travel_strip_valid = 1;
        }
    }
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
    if (method >= s_route.method_count) method = 0;
    m = travel_method_ptr(method);
    g = &g_game;
    gold = currency_get(&g->state, CURRENCY_ID_GOLD);
    if (gold < m->cost_gold) return;
    /* Under-provisioned walkers never leave: the signpost turns them
     * away with a dialogue box (instant carriage needs no rations). */
    if (m->steps > 0 &&
        game_variable_get(&g->state, VARIABLE_ID_PROVISIONS) <
        (int16_t)TRAVEL_MIN_PROVISIONS) {
        g_bk_call_bank = 11;
        g_bk_call_target = (uint16_t)&signpost_nav_reset_banked;
        banked_call_run();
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
    if (m->steps == 0) {
        travel_arrive(g);
        return;
    }
    g_travel_total = m->steps;
    g_travel_left = m->steps;
    /* Walking boots shave steps by material (bank-11 body: the fixed
     * bank is full, AGENTS.md 52.18): cloth eighths, rubber quarters
     * (the old flat boots), leather quarters+eighths.  Shaved before
     * marker generation so checkpoint thresholds match the shorter
     * trip.  Carriages (steps == 0) return above, so boots only ever
     * shorten walks. */
    g_bk_call_bank = 11;
    g_bk_call_target = (uint16_t)&travel_boots_shave_banked;
    g_bk_byte_a = m->steps;
    banked_call_run();
    g_travel_total = (uint8_t)(g_travel_total - g_bk_byte_b);
    g_travel_left = (uint8_t)(g_travel_left - g_bk_byte_b);
    /* Seed the travel stream from the shared RNG (nonzero prevents fixed point). */
    g_travel_rng = rng_next();
    if (!g_travel_rng) g_travel_rng = 0xACE1;
    g_bk_call_bank = 11;
    g_bk_call_target = (uint16_t)&travel_markers_gen_banked;
    banked_call_run();
    g_travel_marching = 1;
    g_travel_march_tick = 0;
    g_travel_msg = TRAVEL_MSG_NONE;
    g_travel_active = 1;
    screen_change(g, SCREEN_JOURNEY);
}

/* Start a route with the signpost picker's method already chosen. */
void travel_start_method(uint8_t route, uint8_t method)
{
    uint8_t count;
    banked_copy(14, &count, &g_travel_route_count, 1);
    if (route >= count) return;
    travel_load_route(route);
    travel_start_loaded(route, method);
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
    g_bk_call_bank = 11;
    g_bk_call_target = (uint16_t)&travel_burn_banked;
    g_bk_byte_a = n;
    g_bk_byte_b = step_mode;
    banked_call_run();
}

/* Open the route's supply merchant (event-executor hook, content.h). */
void travel_open_supply(uint8_t route)
{
    uint8_t count;
    banked_copy(14, &count, &g_travel_route_count, 1);
    if (route >= count) return;
    travel_load_route(route);
    g_travel_route = route;
    g_travel_method = 0xFF;
    g_travel_supply = 1;
    travel_clear_state();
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

/* Single staging helper for the three bank-8 supply bodies (fixed-bank
 * diet: one wrapper instead of three near-identical ones).  Unused
 * g_bk_byte_a values are harmless: bodies that don't take an argument
 * never read it. */
static void travel_call_supply(Game *g, uint16_t target, uint8_t arg)
{
    if (!g) return;
    g_bk_call_bank = 8;
    g_bk_call_target = target;
    g_bk_byte_a = arg;
    banked_call_run();
}

/* Buy g_travel_qty provisions at once (bank-8 body, capped at 99).
 * All-or-nothing: a poorer purse bloups and buys nothing. */
static void travel_buy_supply(Game *g)
{
    travel_call_supply(g, (uint16_t)&travel_supply_buy_banked, 0);
}

/* Nudge the supply quantity (bank-8 body, clamps 1..affordable/99). */
static void travel_adjust_qty(Game *g, uint8_t inc)
{
    travel_call_supply(g, (uint16_t)&travel_supply_qty_banked, inc);
}

/* Buy-once travel gear (bank-8 body, choice in g_bk_byte_a). */
static void travel_buy_gear(Game *g, uint8_t choice)
{
    travel_call_supply(g, (uint16_t)&travel_supply_gear_banked, choice);
}

static void travel_update_supply(Game *g)
{
    if (!g) return;
    if (input_pressed(INPUT_UP)) {
        travel_cycle_choice(g, TRAVEL_SUPPLY_MAX, 0);
        return;
    }
    if (input_pressed(INPUT_DOWN)) {
        travel_cycle_choice(g, TRAVEL_SUPPLY_MAX, 1);
        return;
    }
    if (input_pressed(INPUT_LEFT)) {
        if (g_travel_choice == TRAVEL_SUPPLY_PROV) {
            travel_adjust_qty(g, 0);
        } else {
            travel_cycle_choice(g, TRAVEL_SUPPLY_MAX, 0);
        }
        return;
    }
    if (input_pressed(INPUT_RIGHT)) {
        if (g_travel_choice == TRAVEL_SUPPLY_PROV) {
            travel_adjust_qty(g, 1);
        } else {
            travel_cycle_choice(g, TRAVEL_SUPPLY_MAX, 1);
        }
        return;
    }
    if (input_pressed(INPUT_B)) {
        travel_exit_to_overworld(g);
        return;
    }
    if (input_pressed(INPUT_A) || input_pressed(INPUT_START)) {
        if (g_travel_choice == TRAVEL_SUPPLY_LEAVE) {
            travel_exit_to_overworld(g);
        } else if (g_travel_choice == TRAVEL_SUPPLY_PROV) {
            travel_buy_supply(g);
        } else {
            travel_buy_gear(g, g_travel_choice);
        }
    }
}

/* Arrive: load the route destination, stop travel, switch back to
 * OVERWORLD on the same frame.  Broken kit diverts first: if the wear
 * step removed anything this trip, the destination waits behind the
 * broke popup (same message-view machinery as every other road
 * message) and dismissing it lands.  Faint always wins over breakage:
 * every caller checks faint first. */
static void travel_arrive(Game *g)
{
    const SceneDefinition *def;
    uint8_t scene;
    uint8_t x;
    uint8_t y;
    if (!g) return;
    if (g_travel_broken != 0) {
        /* The trip is over (shortcut arrivals land here with steps
         * left): zero the counter so dismissing the popup resumes
         * into an immediate arrival, then stage the message. */
        g_travel_left = 0;
        travel_show_msg(g, TRAVEL_MSG_BROKE, SFX_BACK);
        return;
    }
    scene = s_route.dest_scene;
    x = s_route.dest_x;
    y = s_route.dest_y;
    travel_abandon(g);
    scene_load(g, scene, x, y);
    screen_change(g, SCREEN_OVERWORLD);
    def = scene_definition_for_map(g->world.map_id);
    audio_play_music(def ? def->music : MUSIC_OVERWORLD);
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

/* Set hero HP in both canonical and engine copies (capped at max). */
static void travel_set_hp(Game *g, uint8_t hp)
{
    uint8_t max_hp;
    if (!g) return;
    max_hp = g->state.party.members[0].max_hp;
    if (hp > max_hp) hp = max_hp;
    g->state.party.members[0].hp = hp;
    g->world.player.hp = hp;
}

/* Faint outcome: back at the starting point in bad shape (HP and
 * cards were staged by travel_do_faint; the journey ends here). */
static void travel_return_origin(Game *g)
{
    const SceneDefinition *def;
    uint8_t scene;
    uint8_t x;
    uint8_t y;
    if (!g) return;
    scene = g_travel_origin_scene;
    x = g_travel_origin_x;
    y = g_travel_origin_y;
    travel_abandon(g);
    scene_load(g, scene, x, y);
    screen_change(g, SCREEN_OVERWORLD);
    def = scene_definition_for_map(g->world.map_id);
    audio_play_music(def ? def->music : MUSIC_OVERWORLD);
}

/* Captured by kobolds: full health, all cards kept, wake in the camp
 * (escape south to the field).  Battle defeat while travelling lands
 * here too -- never a game over on the road. */
void travel_capture(Game *g)
{
    const SceneDefinition *def;
    uint8_t spawn_x;
    uint8_t spawn_y;
    if (!g) return;
    travel_set_hp(g, g->state.party.members[0].max_hp);
    travel_abandon(g);
    /* scene_spawn stages the camp's compiled spawn into g_bk_byte_b/c
     * (x/y), which scene_load consumes on the next line -- no
     * hardcoded coordinates (the level owns its spawn).  Copy out
     * first (AGENTS.md 52.31): scene_load stages its own dispatch,
     * so the staging globals are not safe to read as its call args. */
    scene_spawn(MAP_ACT2_KOBOLD_CAMP);
    spawn_x = g_bk_byte_b;
    spawn_y = g_bk_byte_c;
    scene_load(g, SCENE_ACT2_KOBOLD_CAMP, spawn_x, spawn_y);
    screen_change(g, SCREEN_OVERWORLD);
    def = scene_definition_for_map(g->world.map_id);
    audio_play_music(def ? def->music : MUSIC_DESOLATE);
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
    g_travel_noprov = 0;
    g_travel_broken = 0;
    if (r < TRAVEL_FAINT_SAFE_ROLL) {
        g_travel_faint = TRAVEL_FAINT_SAFE;
        travel_set_hp(g, g->state.party.members[0].max_hp);
    } else if (r < TRAVEL_FAINT_ROBBED_ROLL) {
        g_travel_faint = TRAVEL_FAINT_ROBBED;
        travel_rob_cards(g);
        travel_set_hp(g, TRAVEL_FAINT_BAD_HP);
    } else if (r < TRAVEL_FAINT_ORIGIN_ROLL) {
        g_travel_faint = TRAVEL_FAINT_ORIGIN;
        travel_set_hp(g, TRAVEL_FAINT_BAD_HP);
    } else {
        g_travel_faint = TRAVEL_FAINT_CAPTURE;
        travel_set_hp(g, g->state.party.members[0].max_hp);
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
    g_bk_call_bank = 11;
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
    travel_marker_done();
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
    g_bk_call_bank = 11;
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
    g_bk_call_bank = 11;
    g_bk_call_target = (uint16_t)&travel_cycle_choice_banked;
    g_bk_byte_a = max;
    g_bk_byte_b = down;
    banked_call_run();
}

/* Checkpoint actions (0 hunt, 1 rest, 2 study): consumes the active
 * white checkpoint and dispatches the bank-11 outcome roll (which may
 * yield a positive haul, injury, mosquito slow, or wildlife ambush). */
static void travel_do_camp(Game *g, uint8_t action)
{
    uint8_t sfx;
    uint8_t res;
    uint8_t roll;
    if (!g) return;
    travel_marker_done();
    g_bk_call_bank = 11;
    g_bk_call_target = (uint16_t)&travel_camp_banked;
    g_bk_byte_a = action;
    banked_call_run();
    res = g_bk_byte_b;
    sfx = g_bk_byte_c;
    if (travel_check_faint(g)) {
        return;
    }
    if (res == TRAVEL_CAMP_RES_AMBUSH) {
        roll = (uint8_t)rng_next();
        g_bk_call_bank = 14;
        g_bk_call_target = (uint16_t)&travel_starve_battle_banked;
        g_bk_byte_a = g_travel_method;
        g_bk_byte_b = roll;
        banked_call_run();
        if (g_bk_byte_a != TRAVEL_EVENT_NONE) {
            travel_stage_pick(g, g_bk_byte_a);
            return;
        }
        g_travel_amount = 0;
        g_travel_extra = 0;
        travel_show_msg(g, TRAVEL_MSG_HUNT_HURT, SFX_BACK);
        return;
    }
    audio_play_sfx(sfx);
    if (res == TRAVEL_CAMP_RES_ARRIVE) {
        travel_arrive(g);
        return;
    }
    g->render_cache.valid = false;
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
static void travel_marker_done(void)
{
    if (g_travel_mpending != TRAVEL_EVENT_NONE &&
        g_travel_mpending == g_travel_mdone &&
        g_travel_mdone < g_travel_mcount) {
        g_travel_mdone++;
        g_travel_mpending = TRAVEL_EVENT_NONE;
    }
}

/* Advance one step (1 in-game day; 2 if snow or mosquito-slowed):
 * arrive on zero, stop at the next white checkpoint for player decision,
 * or on the open road check starve ambush -> rare random road event. */
static void travel_advance(Game *g)
{
    const TravelMethod *m;
    uint16_t roll;
    if (!g) return;
    if (g_travel_left == 0) {
        travel_arrive(g);
        return;
    }
    m = travel_method_ptr(g_travel_method);
    g_travel_left--;
    travel_burn(g, 1, 1);
    /* Record the step's weather for the forecast strip (ring indexed
     * by step & 3; extensions append, shortcuts never rewrite it). */
    {
        uint8_t done_now;
        done_now = (uint8_t)(g_travel_total - g_travel_left);
        g_travel_wx_hist[(uint8_t)((uint8_t)(done_now - 1) & 3)] =
            g_travel_weather;
    }
    /* Deliberate order: a faint beats arrival, even on the final step.
     * Collapsing at the gates and being dragged home (or waking at the
     * destination) is the documented gamble, not an oversight. */
    if (travel_check_faint(g)) {
        return;
    }
    if (g_travel_left == 0) {
        travel_arrive(g);
        return;
    }
    /* White checkpoint reached: pause auto-march and let the player
     * decide (HUNT / REST / STUDY MAP or B to continue). */
    g_bk_call_bank = 11;
    g_bk_call_target = (uint16_t)&travel_marker_step_banked;
    banked_call_run();
    if (g_bk_byte_b) {
        audio_play_sfx(SFX_CURSOR);
        g->render_cache.valid = false;
        return;
    }
    roll = rng_next();
    /* Contextual open-road checks:
     * 1. Starving slightly raises ambush odds (~5.5%/step, still rare).
     * 2. Running low on provisions boosts odds of a traveling merchant
     *    selling supplies (~9.4%/step when prov <= 6 and affordable).
     * 3. Otherwise roll the route's biome-specific rare event pool. */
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
    /* Rare random travel event between checkpoints. */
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
        travel_marker_done();
        travel_enter_ruins(g);
        return;
    }
    travel_marker_done();
    travel_show_msg(g, TRAVEL_MSG_IGNORED, SFX_CONFIRM);
}

/* Suspend the journey inside the ruins (1=unlooted, 2=already looted). */
static void travel_enter_ruins(Game *g)
{
    if (!g) return;
    g_travel_in_ruins = game_flag_is_set(&g->state,
        (FlagId)STORY_FLAG_ID_RUINS_CHEST) ? 2 : 1;
    audio_play_sfx(SFX_CONFIRM);
    scene_load(g, SCENE_ACT2_RUINS, 2, 2);
    audio_play_music(MUSIC_DUNGEON);
    screen_change(g, SCREEN_OVERWORLD);
}

/* Leave the ruins back to the journey (looting the chest burns 1 day). */
void travel_resume_from_ruins(Game *g)
{
    if (!g) return;
    if (!g_travel_active) {
        scene_load(g, SCENE_ACT2_FIELD, 5, 7);
        screen_change(g, SCREEN_OVERWORLD);
        audio_play_music(MUSIC_OVERWORLD);
        return;
    }
    if (g_travel_in_ruins == 1 &&
        game_flag_is_set(&g->state, (FlagId)STORY_FLAG_ID_RUINS_CHEST)) {
        travel_burn(g, 1, 0);
        if (travel_check_faint(g)) {
            /* The faint message plays on the journey screen, so leave
             * the ruins first (else the hero sits in the ruins with a
             * journey message that can never show). */
            g_travel_in_ruins = 0;
            g_travel_event = TRAVEL_EVENT_NONE;
            g_travel_choice = 0;
            g_travel_failed = 0;
            g_travel_marching = 1;
            g_travel_march_tick = 0;
            screen_change(g, SCREEN_JOURNEY);
            return;
        }
    }
    g_travel_in_ruins = 0;
    g_travel_event = TRAVEL_EVENT_NONE;
    g_travel_msg = TRAVEL_MSG_NONE;
    g_travel_choice = 0;
    g_travel_failed = 0;
    g_travel_marching = 1;
    g_travel_march_tick = 0;
    audio_play_sfx(SFX_CONFIRM);
    audio_play_music(MUSIC_OVERWORLD);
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
        travel_update_supply(g);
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
            g_travel_event = TRAVEL_EVENT_NONE;
            g_travel_choice = 0;
            g_travel_failed = 0;
            g_travel_marching = 1;
            g_travel_march_tick = 0;
            travel_show_msg(g, TRAVEL_MSG_NONE, SFX_CONFIRM);
        }
        return;
    }
    if (g_travel_event != TRAVEL_EVENT_NONE) {
        travel_update_event(g);
        return;
    }
    /* Auto-marching between checkpoints: hero walks automatically at
     * TRAVEL_MARCH_FRAMES (or slower when mosquito-bitten).  B nudges
     * immediately without waiting out the frame cadence. */
    if (g_travel_marching) {
        if (input_pressed(INPUT_B)) {
            g_travel_march_tick = 0;
            travel_advance(g);
            return;
        }
        step_frames = g_travel_slow ? TRAVEL_MARCH_SLOW_FRAMES
                                    : TRAVEL_MARCH_FRAMES;
        if (++g_travel_march_tick >= step_frames) {
            g_travel_march_tick = 0;
            travel_advance(g);
        }
        return;
    }
    /* Stopped at a white checkpoint: hero waits indefinitely for the
     * player to choose HUNT / REST / STUDY MAP (A) or CONTINUE (B). */
    if (input_pressed(INPUT_UP) || input_pressed(INPUT_LEFT)) {
        travel_cycle_choice(g, 2, 0);
        return;
    }
    if (input_pressed(INPUT_DOWN) || input_pressed(INPUT_RIGHT)) {
        travel_cycle_choice(g, 2, 1);
        return;
    }
    if (input_pressed(INPUT_B)) {
        travel_marker_done();
        g_travel_marching = 1;
        g_travel_march_tick = 0;
        audio_play_sfx(SFX_CONFIRM);
        travel_advance(g);
        return;
    }
    if (input_pressed(INPUT_A) || input_pressed(INPUT_START)) {
        travel_do_camp(g, g_travel_choice);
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
    travel_marker_done();
    travel_burn(&g_game, s_event.victory_days, 0);
    if (travel_check_faint(&g_game)) {
        return;
    }
    audio_play_music(MUSIC_OVERWORLD);
    g_travel_failed = 0;
    g_travel_msg = TRAVEL_MSG_WON;
}
