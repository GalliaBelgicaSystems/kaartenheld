#pragma bank 11

#include <stdint.h>
#include "banked.h"
#include "game.h"
#include "game_ids.h"
#include "actor.h"

extern uint8_t g_oam_tilecache_valid;

/* Slime-trio spawn (game content, shares GAME_EVENT_BANK).
 * Dispatched from the event executor's EVENT_ACTION_SPAWN_SLIME_TRIO
 * branch via the WRAM trampoline.  Lives in the event-table bank
 * precisely so its row scan is an in-bank read (a bank-2 body would
 * read garbage: the table is not mapped there).
 *
 * The slime knight's armor breaks open on defeat: its runtime slot
 * becomes a slime-trio encounter in place (same tile, solo=0 so the
 * stock trio clones engage).  Finds the felled knight slot by entity
 * + inactive (the defeat path deactivates first); silent no-op if
 * none matches.  Reuses the slot, so no scene rows and no actor cap
 * are consumed.  The ow byte comes from the event row itself (same
 * bank: direct reads), pinned to the resolver by validate.py
 * --spawn-refs, never hand-synced.
 *
 * Dynamic spawn (actor_id 0, untracked): like all runtime actors it
 * rebuilds from definitions on scene load, so the trio despawns on
 * reload (the knight stays defeated).  Documented, not a bug: the
 * bonus trio is a one-time session reward for the kill, consistent
 * with non-persistent runtime state (AGENTS.md §53.1).  ai_type is
 * CHASE (not stationary): the trio surges toward the player, so the
 * walkthrough and any nearby hero reliably re-engage it wherever
 * the knight fell.
 *
 * Self-contained: WRAM (g_game, s_actor_names) plus in-bank reads of the
 * event table (this file shares GAME_EVENT_BANK).  No fixed-bank calls. */
extern char s_actor_names[MAX_WORLD_ACTORS][13];
extern const EventDefinition g_events[];

void game_slime_trio_spawn_banked(void)
{
    World *w = &g_game.world;
    uint8_t ow = 8;
    uint8_t i, j;
    uint8_t found;

    /* Resolve our ow byte from our own event row (first
     * SPAWN_SLIME_TRIO action in the table).  This file shares
     * GAME_EVENT_BANK precisely so these are in-bank reads: the event
     * table is NOT mapped while other banks run, so this scan must never
     * move to another bank (that cross-bank wild read was the 2026-11-03
     * spawn failure). */
    found = 0;
    for (i = 0; i < GAME_EVENT_COUNT; i++) {
        const EventDefinition *d = &g_events[i];
        for (j = 0; j < d->action_count && j < MAX_EVENT_ACTIONS; j++) {
            if (d->actions[j].type == EVENT_ACTION_SPAWN_SLIME_TRIO) {
                ow = d->actions[j].arg0;
                found = 1;
                break;
            }
        }
        if (found) break;
    }
    if (!found) return;

    for (i = 0; i < MAX_WORLD_ACTORS; i++) {
        WorldActorRuntime *a = &w->actors[i];
        if (a->id == ENTITY_ID_SLIME_KNIGHT && !a->active) {
            a->active = 1;
            a->id = (EntityId)ENTITY_ID_SLIME;
            a->hp = 10;
            a->max_hp = 10;
            a->flags = ACTOR_STATE_NONE;
            a->gold_reward = 5;
            a->reward_currency = CURRENCY_ID_GOLD;
            s_actor_names[i][0] = 'S';
            s_actor_names[i][1] = 'L';
            s_actor_names[i][2] = 'I';
            s_actor_names[i][3] = 'M';
            s_actor_names[i][4] = 'E';
            s_actor_names[i][5] = '\0';
            a->display_name = s_actor_names[i];
            a->visual = 'E';
            a->sprite_kind = SPRITE_KIND_ENEMY;
            a->ow_type = ow;
            a->spawn_x = a->x;
            a->spawn_y = a->y;
            a->ai_type = AI_CHASE;
            a->ai_step = 0;
            a->ai_timer = 0;
            a->move_state = 0;
            a->move_target_x = a->x;
            a->move_target_y = a->y;
            a->move_progress = 0;
            a->battle_type = BATTLE_SLIME;
            a->solo = 0;
            a->actor_id = 0;
            /* The morph rewrites resolve inputs (kind/visual/ow/ai) in
             * place: drop the OAM tile cache (WRAM, bank-independent)
             * so the next pass recomputes. */
            g_oam_tilecache_valid = 0;
            return;
        }
    }
}

/* In-session static removal (dispatched from the event executor's
 * EVENT_ACTION_DESPAWN_ACTOR branch via the WRAM trampoline; the
 * engaged static's pointer arrives in g_bk_ptr_a).  Spawn/despawn
 * siblings: the trio morph creates a runtime actor, this removes a
 * static one -- unlocked doors vanish the moment the key turns,
 * while the loader's spawn_flag gates own cross-session absence.
 *
 * Pointer match, not id/position (ids repeat per zone, §53.8); the
 * executor passes the exact engaged pointer, so a repeated bump
 * can never remove the wrong door.  Order-insensitive
 * swap-with-last (actor_find_at scans linearly): silent no-op for
 * a NULL or already-gone static (MAP_ENTER/ACTOR_DEFEATED events
 * never engage one).
 *
 * Self-contained: WRAM only (the static table, the staging
 * pointer, the OAM cache flag).  No fixed-bank calls, no
 * interrupt ops (trampoline contract, AGENTS.md §52.11.3). */
void game_static_despawn_banked(void)
{
    const StaticActorDefinition *actor;
    EntityId id;
    int16_t k;
    uint8_t *dst;
    const uint8_t *src;
    uint8_t n;

    actor = (const StaticActorDefinition *)g_bk_ptr_a;
    if (actor == NULL) return;
    if (g_bk_byte_a != 0 || g_bk_byte_b != 0) {
        for (k = 0; k < (int16_t)g_static_actor_count; k++) {
            if (&g_static_actors[(uint8_t)k] == actor) {
                g_static_actors[(uint8_t)k].x = g_bk_byte_a;
                g_static_actors[(uint8_t)k].y = g_bk_byte_b;
                g_oam_tilecache_valid = 0;
                break;
            }
        }
        return;
    }
    /* Paired door tiles share one entity id (two exits, one lock):
     * unlocking either tile must clear both, so remove every static
     * carrying the engaged actor's id, not just the engaged slot.
     * Doors are the only DESPAWN_ACTOR users, so the wider removal
     * is contained to them. */
    id = actor->id;
    for (k = (int16_t)g_static_actor_count - 1; k >= 0; k--) {
        if (g_static_actors[(uint8_t)k].id != id) continue;
        /* Byte copy, never a struct assignment: SDCC compiles a
         * whole-row assignment to `call ___memcpy`, and a fixed-bank
         * library call from inside a banked body jumps into the
         * CONTENT bank's window at the fixed address -- the guest
         * hangs (dead lock, breakpoint never returns) instead of
         * removing the door.  The loop is inlined. */
        dst = (uint8_t *)&g_static_actors[(uint8_t)k];
        src = (const uint8_t *)&g_static_actors[g_static_actor_count - 1u];
        n = (uint8_t)sizeof(StaticActorDefinition);
        while (n--) { *dst++ = *src++; }
        g_static_actor_count--;
    }
    g_oam_tilecache_valid = 0;
}
