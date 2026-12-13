#pragma bank 12

#include "world.h"
#include "banked.h"
#include "tile_walk.h"

#ifdef TRAVEL_DEMO
#include "actor.h"
#include "audio.h"
/* Morning-raid arena exits (travel demo only): game-layer journey state.
 * Engine files must not include game-layer headers (AGENTS.md 55.1);
 * the game layer (travel.c, tb_morning_raid) is the sole writer.
 * 2 = live raid detour (TRAVEL_DETOUR_RAID); max_left is the staged
 * per-route survivor allowance (floor(20%) of hostile count). */
extern uint8_t g_travel_in_ruins;
extern uint8_t g_travel_raid_max_left;
#endif

/* Bank-15 movement body (src/world/edge_banked.c): pure WRAM/staged
 * arithmetic, moved out of bank 2 (which sits hard against 16 KB). */

static uint8_t edge_walkable(const World *w, uint8_t x, uint8_t y)
{
    uint8_t tile;
    if (!w || x >= w->width || y >= w->height) return 0;
    tile = w->map[y][x];
    if (tile == TILE_FLOOR) return 1;
    if (tile >= TILE_DESOLATE_FLOOR_00 && tile <= TILE_DESOLATE_FLOOR_03) return 1;
    if (tile == TILE_DESOLATE_FLOOR_PLAIN) return 1;
    if (tile_landscape_walkable(tile)) return 1;
    return 0;
}

/* Whole-edge predicate + walkability. In: g_bk_ptr_a = World* (written
 * directly: outcome/param/dir/target), g_bk_ptr_b = 4 neighbor bytes
 * (n/s/e/w, MAP_NONE = no link), g_bk_byte_a/b = target x/y.
 * MOVE_OUTCOME_NONE = blocked. A linked edge cell must also be
 * walkable (walls stay walls); point-exit triggers are handled
 * fixed-side and take precedence. Writing through the staged World
 * pointer follows the banked-call contract (AGENTS.md 52.11.1). */
void world_gate_check_banked(void)
{
    World *w = (World *)g_bk_ptr_a;
    const uint8_t *nbr = (const uint8_t *)g_bk_ptr_b;
    uint8_t tx = g_bk_byte_a;
    uint8_t ty = g_bk_byte_b;
    uint8_t i;
    uint8_t hmax;
    uint8_t wmax;

    /* move_param/dir keep stale values on NORMAL/BLOCKED paths; the
     * fixed side reads them only for EXIT (staged there) and EDGE.
     * Reset the outcome BEFORE the null-def early return: a stale
     * NORMAL/EXIT/ENCOUNTER would otherwise let the fixed side commit a
     * phantom move. */
    if (!w) return;
    w->move_outcome = MOVE_OUTCOME_NONE;
#ifdef TRAVEL_DEMO
    /* Raid-arena border gate (cardinal path): any border step of a live
     * raid detour never walks there.  Counts live hostiles (tutor
     * excluded); cleared stages RAID_EXIT (fixed commit resumes the
     * journey), otherwise a no-actor ENCOUNTER (fixed commit BLOCKEDs
     * cleanly, even onto walkable archway art).  Fires before the
     * walkability gate so wall borders also exit. */
    if (g_travel_in_ruins == 2 &&
        (tx == 0 || ty == 0 || tx >= w->width || ty >= w->height ||
         tx == (uint8_t)(w->width - 1) || ty == (uint8_t)(w->height - 1))) {
        uint8_t alive = 0;
        uint8_t k;
        for (k = 0; k < MAX_WORLD_ACTORS; k++) {
            if (w->actors[k].active != 0 &&
                w->actors[k].ai_type != AI_TUTOR) {
                alive++;
            }
        }
        w->move_target_x = tx;
        w->move_target_y = ty;
        if (alive <= g_travel_raid_max_left) {
            w->move_outcome = MOVE_OUTCOME_RAID_EXIT;
        } else {
            w->move_outcome = MOVE_OUTCOME_ENCOUNTER;
            w->encounter_actor_index = NO_ACTOR_INDEX;
            g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        }
        return;
    }
#endif
    if (!nbr || !edge_walkable(w, tx, ty)) return;
    w->move_outcome = MOVE_OUTCOME_NORMAL;
    w->move_target_x = tx;
    w->move_target_y = ty;
    /* NbrEdge order matches the neighbor-byte order (n,s,e,w), so the
     * index doubles as the staged direction. E/W order is irrelevant:
     * tx == 0 and tx == wmax are mutually exclusive (w > 1), as are
     * the ty tests, so corners resolve identically to the old explicit
     * chain (and to the planner's N/S/W/E priority). */
    hmax = (uint8_t)(w->height - 1);
    wmax = (uint8_t)(w->width - 1);
    for (i = 0; i < 4; i++) {
        uint8_t on;
        if (i == 0) on = (ty == 0);
        else if (i == 1) on = (ty == hmax);
        else if (i == 2) on = (tx == wmax);
        else on = (tx == 0);
        if (on && nbr[i] != MAP_NONE) {
            w->move_outcome = MOVE_OUTCOME_EDGE;
            w->move_param = nbr[i];
            w->move_dir = i;
            break;
        }
    }
}

/* Edge crossings land on the neighbor's spawn (player.spawn, per-level
 * Spawn-layer property): no row mirroring, so linked levels need no edge
 * alignment. The entry spawn lives in SceneDefinition (scene_spawn_banked);
 * this file owns only the crossing predicate above. */
