#include "event.h"
#include "game.h"
#include "telemetry.h"
#include "screen.h"
#include "rpg/deck.h"
#include "rpg/currency.h"
#include "banked.h"
#ifdef TRAVEL_DEMO
#include "content.h"
#endif

/* Game-layer slime-trio spawn body (src/game/slime_trio_spawn_banked.c,
 * ROM bank 11 = GAME_EVENT_BANK.  Declared here so the fixed-bank
 * executor can take its address for the trampoline. */
void game_slime_trio_spawn_banked(void);
/* In-session static removal (same file/bank: the engaged static's
 * pointer arrives via g_bk_ptr_a).  Companion to the spawn body:
 * doors vanish the moment they unlock. */
void game_static_despawn_banked(void);

/* ── Event engine ──────────────────────────────────────────────────
 * The engine matches events against a table registered by the game layer
 * (event_init, called from src/game/events.c).  First match wins; for
 * INTERACT events more specific conditions must precede the fallback.
 *
 * The table may live in a banked ROM region (see game_ids.h
 * GAME_CONTENT_BANK): every row is copied into a WRAM scratch copy before
 * it is read, so callers never touch banked data and the bank register is
 * always restored to 0.  event_get_row() returns the scratch copy; a
 * returned pointer is only valid until the next row access. */
static const EventDefinition *g_events;  /* BSS (52.27) */
static uint8_t g_event_count;
/* BSS: event_init() (via game_content_init() at every boot) sets the home
 * bank before any row is read. */
static uint8_t g_event_bank;
static EventDefinition g_event_scratch;

/* banked_copy() takes a uint8_t byte count; a larger row cannot be staged. */
typedef char event_def_fits_banked_copy[sizeof(EventDefinition) <= 255 ? 1 : -1];

void event_init(const EventDefinition *table, uint8_t count, uint8_t bank)
{
    g_events = table;
    g_event_count = count;
    g_event_bank = bank;
}

static const EventDefinition *event_get_row(uint8_t i)
{
    banked_copy(g_event_bank, &g_event_scratch, &g_events[i], sizeof(EventDefinition));
    return &g_event_scratch;
}

static bool event_condition_met(const GameState *state, const EventCond *cond)
{
    int16_t v;
    uint8_t t = cond->type;
    if (t == EVENT_COND_FLAG) {
        return game_flag_is_set(state, (FlagId)cond->id) == cond->flag_set;
    }
    if (t == EVENT_COND_VARIABLE) {
        v = game_variable_get(state, (VariableId)cond->id);
    } else if (t == EVENT_COND_ITEM_COUNT) {
        v = (int16_t)deck_collection_count(&state->cards, (CardId)cond->id);
    } else {
        return true;
    }
    return cond->at_least ? (v >= cond->value) : (v == cond->value);
}

static bool event_conds_met(const GameState *state, const EventDefinition *def)
{
    uint8_t i;
    for (i = 0; i < def->cond_count; i++) {
        if (!event_condition_met(state, &def->conds[i])) return false;
    }
    return true;
}

/* actor is the engaged static (or NULL for MAP_ENTER/ACTOR_DEFEATED
 * triggers); DESPAWN_ACTOR removes exactly that static. */
static void event_execute_actions(Game *g, const EventDefinition *def,
                                  const StaticActorDefinition *actor,
                                  bool *dialogue_started)
{
    uint8_t i;
    for (i = 0; i < def->action_count; i++) {
        const EventAction *a = &def->actions[i];
        uint8_t t = a->type;
        uint16_t a0 = a->arg0;
        int16_t a1 = a->arg1;
        bool ok;
        if (t == EVENT_ACTION_DIALOGUE) {
            dialogue_start_def(&g->dialogue, (DialogueId)a0);
            if (dialogue_started) *dialogue_started = true;
        } else if (t == EVENT_ACTION_SET_FLAG) {
            game_flag_set(&g->state, (FlagId)a0);
        } else if (t == EVENT_ACTION_CLEAR_FLAG) {
            game_flag_clear(&g->state, (FlagId)a0);
        } else if (t == EVENT_ACTION_SET_VARIABLE) {
            game_variable_set(&g->state, (VariableId)a0, a1);
        } else if (t == EVENT_ACTION_ADD_VARIABLE) {
            game_variable_add(&g->state, (VariableId)a0, a1);
        } else if (t == EVENT_ACTION_SCENE_CHANGE) {
            /* Must not run in the same event as EVENT_ACTION_DIALOGUE:
             * the new map is not rendered until the next overworld
             * frame, so a same-frame dialogue would take the LCD-on
             * overlay over stale VRAM.  Keep scene-changing and
             * dialogue-starting events separate (no shipped event
             * combines them; interaction_on_dialogue_end also never
             * changes scenes for the same reason). */
            scene_load(g, (SceneId)a0, (uint8_t)a1, (uint8_t)a->arg2);
        } else if (t == EVENT_ACTION_ADD_ITEM) {
            ok = deck_collection_add(&g->state.cards, (CardId)a0, (uint8_t)a1);
#ifdef DEBUG_BUILD
            if (ok) {
                telemetry_emit(EVENT_CARD_ADDED_TO_COLLECTION, (uint8_t)a0, (uint8_t)a1, 0, 0);
            }
#else
            (void)ok;
#endif
            /* A failed grant aborts the event: later actions (quest
             * flags, loot state) must not apply for an item the player
             * never received (e.g. opening a chest with a full
             * collection would otherwise consume the one-shot). */
            if (!ok) break;
        } else if (t == EVENT_ACTION_ADD_CURRENCY) {
            currency_add(&g->state, (CurrencyId)a0, a1);
        } else if (t == EVENT_ACTION_REMOVE_ITEM) {
            ok = deck_collection_remove(&g->state.cards, (CardId)a0, (uint8_t)a1);
#ifdef DEBUG_BUILD
            if (ok) {
                telemetry_emit(EVENT_CARD_REMOVED_FROM_COLLECTION, (uint8_t)a0, (uint8_t)a1, 0, 0);
            }
#else
            (void)ok;
#endif
        } else if (t == EVENT_ACTION_SPAWN_SLIME_TRIO) {
            /* Slime-knight armor split (game content): the
             * felled knight's runtime slot becomes a slime-trio
             * encounter in place.  Thin dispatch only -- the body
             * lives in the event-table bank so its row scan is an
             * in-bank read (all builds share bank 11 now; the old
             * travel bank-12 split is gone).  Keeps engine files free
             * of game ids (AGENTS.md §55.1). */
            g_bk_call_bank = g_event_bank;
            g_bk_call_target = (uint16_t)&game_slime_trio_spawn_banked;
            banked_call_run();
        } else if (t == EVENT_ACTION_DESPAWN_ACTOR) {
            /* In-session removal of the engaged static (the loader's
             * spawn_flag/defeat gates own cross-session absence; this
             * owns the moment it vanishes).  The struct-copy loop does
             * not fit the travel fixed bank (bank 1 overflow), so the
             * body runs banked like SPAWN_SLIME_TRIO: stage the engaged
             * static's pointer, trampoline to the event-table bank. */
            if (actor != NULL) {
                g_bk_call_bank = g_event_bank;
                g_bk_call_target = (uint16_t)&game_static_despawn_banked;
                g_bk_ptr_a = (void *)actor;
                g_bk_byte_a = (uint8_t)a0;
                g_bk_byte_b = (uint8_t)a1;
                banked_call_run();
            }
        } else if (t == EVENT_ACTION_AUTOSAVE) {
            /* Stage an autosave (game_update flushes once, on canonical
             * state).  Generic mechanism; the game rows decide when. */
            g_autosave_pending = 1;
#ifdef TRAVEL_DEMO
        } else if (t == EVENT_ACTION_TRAVEL_SUPPLY) {
            /* Travel-demo supply view (game layer, travel.c): signpost
             * voyage overview (a1 == 0) or roadside merchant shop (a1 == 1). */
            travel_open_supply((uint8_t)a0, (uint8_t)a1);
#endif
        }
    }
}

#ifdef DEBUG_BUILD
static bool event_map_matches(MapId def_map, MapId map)
{
    if (def_map == EVENT_MAP_ANY || map == EVENT_MAP_ANY) return true;
    /* Frozen harness-test fixtures run on TEST_* maps (6..11) while the
     * single event table is written against the real maps (0..5): alias
     * test maps to their real counterparts so one table drives both worlds. */
    if (map >= MAP_TEST_FIELD && map < (MapId)(MAP_TEST_FIELD + MAP_TEST_COUNT)) {
        map = (MapId)(map - MAP_TEST_FIELD);
    }
    return def_map == map;
}

static bool event_world_map_matches(const Game *g, MapId def_map)
{
    return event_map_matches(def_map, g->world.map_id);
}
#endif

static const EventDefinition *event_first_match(Game *g, EventTriggerType trigger,
                                                EntityId actor, MapId map)
{
    uint8_t i;
    if (!g_events) return NULL;
    for (i = 0; i < g_event_count; i++) {
        const EventDefinition *def = event_get_row(i);
        if (def->trigger != trigger) continue;
        if (actor != ENTITY_ID_NONE && def->actor != ENTITY_ID_NONE && def->actor != actor) continue;
#ifdef DEBUG_BUILD
        if (!event_map_matches(def->map, map)) continue;
#else
        if (map != EVENT_MAP_ANY && def->map != EVENT_MAP_ANY && def->map != map) continue;
#endif
        if (!event_conds_met(&g->state, def)) continue;
        return def;
    }
    return NULL;
}

ActorEngageResult event_engage_actor(Game *g, const StaticActorDefinition *actor, MapId map)
{
    bool dialogue_started = false;
    const EventDefinition *def;

    if (!g || !actor) return ENGAGE_NONE;

    def = event_first_match(g, EVENT_TRIGGER_INTERACT, actor->id, map);
    if (def) {
        telemetry_emit(EVENT_SCRIPT_TRIGGERED, (uint8_t)def->id, 0, 0, 0);
        event_execute_actions(g, def, actor, &dialogue_started);
        return dialogue_started ? ENGAGE_DIALOGUE : ENGAGE_NONE;
    }
    return ENGAGE_NONE;
}

void event_resolve_map_enter(Game *g, MapId to_map)
{
    bool dialogue_started = false;
    const EventDefinition *def;

    if (!g) return;

    /* Gate crossing ends any merchant engagement (same rule as
     * scene_load, which gate walks bypass): selling stays doorstep-bound
     * to the buying shop.  This runs only on MAP_CHANGED (sole caller is
     * the overworld gate branch), before MAP_ENTER events, none of which
     * read shop state. */
    g->shop_id = 0;

    def = event_first_match(g, EVENT_TRIGGER_MAP_ENTER, ENTITY_ID_NONE, to_map);
    if (def) {
        telemetry_emit(EVENT_SCRIPT_TRIGGERED, (uint8_t)def->id, 0, 0, 0);
        event_execute_actions(g, def, NULL, &dialogue_started);
    }
}

void event_resolve_actor_defeated(Game *g, ActorId actor_id, EntityId entity_id)
{
    uint8_t i;
    bool dialogue_started = false;
#ifndef DEBUG_BUILD
    MapId world_map;
#endif

    /* Runs for EVERY hostile defeat, including non-persistent actors
     * (actor_id 0), so their kills count toward quest progress.  Unlike
     * INTERACT and MAP_ENTER (first-match), ACTOR_DEFEATED events are
     * all-match: a specific defeat event (e.g. the boss) does NOT suppress
     * the generic fallback counter. */
    if (!g || !g_events) return;
    (void)actor_id;
#ifndef DEBUG_BUILD
    world_map = g->world.map_id;
#endif

    for (i = 0; i < g_event_count; i++) {
        const EventDefinition *def = event_get_row(i);
        if (def->trigger != EVENT_TRIGGER_ACTOR_DEFEATED) continue;
        if (def->actor != ENTITY_ID_NONE && def->actor != entity_id) continue;
#ifdef DEBUG_BUILD
        if (def->map != EVENT_MAP_ANY && !event_world_map_matches(g, def->map)) continue;
#else
        if (def->map != EVENT_MAP_ANY && def->map != world_map) continue;
#endif
        if (!event_conds_met(&g->state, def)) continue;

        telemetry_emit(EVENT_SCRIPT_TRIGGERED, (uint8_t)def->id, 0, 0, 0);
        event_execute_actions(g, def, NULL, &dialogue_started);
    }
}
