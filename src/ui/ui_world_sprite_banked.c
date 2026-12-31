#pragma bank 4

#include <stdint.h>
#include "game.h"
#include "game_ids.h"
#include "world.h"
#include "actor.h"
#include "ui.h"
#include "banked.h"
#include "battle_data.h"
#include "gfx/rpg_tile_lookup.h"
#include "ap_tiles_generated.h"

/* HUD marker state owned by the bank-8 tick (marks_banked.c, WRAM BSS):
 * per-actor marks recomputed every frame. */
extern uint8_t g_actor_marks[];
extern uint8_t g_static_marks[];

/* Fixed OAM entries for HUD markers (see ACTOR_MARK_* in actor.h):
 * quest "?" / pursuer "!" above actors.  Fixed slots (never the running
 * actor cursor) so markers never shift actor entries (verify-oam asserts
 * absolute slots).  Slots 30-37 cover up to 8 markers; additional marked
 * actors are skipped.  ui_sprite_begin_transition() hides the whole table
 * on screen changes so markers never leak into battle. */
#define MARK_OAM_BASE 30u
#define MARK_OAM_LAST 37u

/* Draw one HUD marker above (px, py) (actor top-left pixel, camera
 * already subtracted) and advance the fixed slot.  Skips (without
 * consuming a slot) when kind is NONE, slots are exhausted, or the
 * marker would sit off-screen.  Stale slots are cleared by the
 * hide-remainder loop at the end of the pass, so a disappearing marker
 * never leaves a ghost sprite. */
static void mark_draw(uint8_t px, uint8_t py, uint8_t kind, uint8_t *slot)
{
    volatile uint8_t *e;
    if (kind == ACTOR_MARK_NONE || *slot > MARK_OAM_LAST) return;
    e = (volatile uint8_t *)(0xC000u + ((uint16_t)*slot << 2));
    (*slot)++;
    if (px >= 160 || py < 8 || py >= 136) {
        e[0] = 0;
        e[2] = 0;
        return;
    }
    e[0] = (uint8_t)(py + 8); /* one cell above the head + OAM offset */
    e[1] = (uint8_t)(px + 8);
    if (kind == ACTOR_MARK_QUEST) {
        e[2] = QUESTION_TILE;
        e[3] = QUESTION_OBJ;
    } else {
        e[2] = EXCLAIM_TILE;
        e[3] = EXCLAIM_OBJ;
    }
}

/* ── Overworld actor sprites + castle boss background (bank-3 body) ──
 * The data-driven SPRITE_KIND_* OAM choice, the per-actor shadow-OAM write
 * (position + tile + prop) and the castle-boss 2x2 background-tile draw live
 * in bank 3 (like ui_color_banked) so the fixed-bank ui.c stays under
 * 0x8000 (AGENTS.md §52.18 / §55.5).  ui_draw_actors_sprites() dispatches
 * this one banked pass per frame via the staging globals; the caller only
 * stages the World pointer and reads nothing back (shadow OAM 0xC000 is
 * WRAM, always mapped). */

#ifdef DEBUG_BUILD
extern uint8_t g_tilemap_mirror[32 * 32];
#endif

static void boss_vram_cell(uint16_t idx, uint8_t tile)
{
    BANKED_VRAM_WRITE((volatile uint8_t *)(0x9800u + idx), tile);
#ifdef DEBUG_BUILD
    g_tilemap_mirror[idx] = tile;
#endif
}

/* Shadow OAM WRAM base (GBDK's global `shadow_OAM` at 0xC000).  Each entry
 * is 4 bytes: y, x, tile, attr.  Written directly (WRAM is always mapped)
 * so the fixed-bank caller need not loop over actors. */
#define SHADOW_OAM_BASE 0xC000u
#define OAM_SLOT_ACTOR0 1u  /* hostile slots start at OAM entry 1 */
/* Static slots follow the hostile block via the running cursor, capped at
 * OAM_STATIC_LAST (entry 29): entries 30-37 are the fixed HUD-marker
 * slots and 38 is the player, so an uncapped overflow would stomp a
 * badge (or the hero).  Real content never reaches the cap (busiest map:
 * 7 hostiles + 0 statics); the cap keeps the invariant structural. */
#define OAM_STATIC_LAST 29u
/* (Static actors follow the hostile block via a running cursor; their base
 * is OAM_SLOT_ACTOR0 + the sum of each hostile's w*h sprite cells, which
 * equals OAM_SLOT_ACTOR0 + MAX_WORLD_ACTORS when every hostile is 1x1.) */

/* Sub-tile position of an actor mid-step (replica of world_actor_px/py,
 * see src/world/px_banked.c).  bank-3 bodies must not call fixed-bank code. */
static uint8_t spr_axis_px(const WorldActorRuntime *a, uint8_t axis)
{
    uint8_t ax = (axis == 0) ? a->x : a->y;
    uint8_t tx = (axis == 0) ? a->move_target_x : a->move_target_y;
    uint8_t pr = a->move_progress;
    uint8_t px = (uint8_t)(ax << 3);
    if (a->move_state) {
        if (tx > ax) return (uint8_t)(px + pr);
        if (tx < ax) return (uint8_t)(px - pr);
    }
    return px;
}

/* SPRITE_KIND_* -> OAM tile/prop.  Single source for both loops below.
 * Chests read the shared-blobs treasure-chest row (same bank: direct
 * read): closed frame, or the open frame once chest_is_open_banked says
 * the staged chest was looted.  The hostile loop never stages a chest
 * (no hostile compiles to SPRITE_KIND_CHEST), so it shows closed.
 * SPRITE_KIND_ENEMY reads the actor's enemy-type row (same bank: direct
 * read) for its shared OAM base, frames, and palette; unknown rows fall
 * back to the ASCII glyph.  A never-moving actor (still == 0, i.e. plain
 * AI_NONE) with an idle row shows the standing pose instead of the walk
 * frames; the idle row is a single frame, so the anim step does not
 * advance it.  Callers pass the raw ai_type byte (AI_NONE is 0, never
 * compared: bank 4 release layout is full); movers -- walking, chasing
 * or merely pausing between steps -- always take walk frames.  Statics
 * pass 0 (never move).  Idle base 0 means none (blob ids start at 100,
 * so the fallback is always the walk row). */
static uint8_t sprite_tile_for(uint8_t kind, uint8_t visual,
                                uint8_t anim, uint8_t ow_type, uint8_t *prop,
                                uint8_t still)
{
    switch (kind) {
        case SPRITE_KIND_LOCK:
            /* Locked-door glyph: a plain font '+' (ASCII '+' is unused by
             * any actor visual), NOT a custom OAM tile.  A resident tile
             * (ex-OAM 126) collides with the battle EXCLAIM stream and
             * the overworld-entry restore then clobbers every '!'
             * spot alert into a padlock.  The LOCK kind stays distinct
             * from ASCII so the tilemap-stamp pass in ui.c (ASCII-only)
             * keeps the terrain under the sprite. */
            *prop = 0;
            return (uint8_t)(ui_font_tile_base + (uint8_t)(visual - ' '));
        case SPRITE_KIND_CHEST:
            if (ow_type < g_enemy_type_count) {
                const EnemyTypeDef *t = g_enemy_types[ow_type];
                if (t->ow_tile != 0xFF) {
                    *prop = t->ow_palette;
                    return t->ow_tile;
                }
            }
            *prop = 0;
            return 0;
        case SPRITE_KIND_ENEMY:
            if (ow_type < g_enemy_type_count) {
                const EnemyTypeDef *t = g_enemy_types[ow_type];
                if (t->ow_tile != 0xFF) {
                    *prop = t->ow_palette;
                    if (!still && t->ow_idle_tile) {
                        return t->ow_idle_tile;
                    }
                    if (t->ow_frames > 1) {
                        /* Blink row (bit 7): asymmetric reveal -- rest pose
                         * unless the fixed caller staged the reveal bit
                         * (last ~10 of every 64 anim ticks) in g_bk_byte_c,
                         * read here before the chest path below repurposes
                         * it.  Flash frame is ow_tile + 1. */
                        if ((t->ow_frames & 0x80) && !g_bk_byte_c) {
                            return t->ow_tile;
                        }
                        return (uint8_t)(t->ow_tile + anim);
                    }
                    return t->ow_tile;
                }
            }
            *prop = 0;
            return (uint8_t)(ui_font_tile_base + (uint8_t)(visual - ' '));
        case SPRITE_KIND_BOSS:
        case SPRITE_KIND_TILE: /* background-art: cell owns the visuals */
            *prop = 0;
            return 0;
        default: /* SPRITE_KIND_ASCII */
            *prop = 0;
            return (uint8_t)(ui_font_tile_base + (uint8_t)(visual - ' '));
    }
}


/* Per-actor OAM tile cache (hostile loop only).
 *
 * The hostile OAM pass overruns VBlank at 6-7 actives: every active actor
 * ran sprite_tile_for (banked table derefs) plus a second enemy-table
 * deref for the multi-tile branch every frame, and vsync then catches
 * every 2nd VBlank -- the whole game drops to half speed while the
 * timer-ISR music stays fine (PyBoy: 17-18 ticks/move-commit vs 9-10).
 *
 * This caches the resolve instead: tile/prop/size are a PURE function of
 * (sprite_kind, visual, ow_type, ai_type-as-still, anim, g_bk_byte_c) --
 * no position, map, screen, or identity inputs (verified by inspection of
 * sprite_tile_for and the multi-tile branch above; ui_font_tile_base is
 * boot-constant, g_enemy_types static).  Positions, markers, and OAM
 * writes still run every frame, so nothing is ever stale; only the table
 * work is skipped on frames where the global key matches.
 *
 * Invalidation is event-driven, not per-slot-checked (a per-slot input
 * compare costs nearly as much as the resolve under SDCC codegen):
 * a recompute-all runs when anim flips (1 in 16 frames), when the blink
 * reveal bit flips, or when g_oam_tilecache_valid is clear.  The flag is
 * cleared by the ONLY two sites that mutate resolve inputs mid-stay --
 * actor_load_scene_banked (respawns) and slime_trio_spawn_banked (morphs
 * a dead knight slot into trio members in place).  Verified exhaustive by
 * grep: no other writer of visual/sprite_kind/ow_type/ai_type on
 * WorldActorRuntime exists.  Kills only flip active (live-checked every
 * frame; stale entries are never read while inactive) and every
 * reactivation flows through one of the two clearing sites.  Story state
 * is deliberately NOT a cache input: the chest open/closed +1 is applied
 * live after the cache read (chest_is_open_banked, same bank), so every
 * flag/variable writer -- direct byte writes, save/scenario loads,
 * SET_FLAG -- is covered without the RPG layer knowing about this cache.
 * ~31 B BSS; no fixed-bank cost (AGENTS.md 52.18). */
static uint8_t s_oc_tile[MAX_WORLD_ACTORS];
static uint8_t s_oc_prop[MAX_WORLD_ACTORS];
static uint8_t s_oc_gw[MAX_WORLD_ACTORS];
static uint8_t s_oc_gh[MAX_WORLD_ACTORS];
static uint8_t s_oc_static_tile[MAX_STATIC_ACTORS];
static uint8_t s_oc_static_prop[MAX_STATIC_ACTORS];
static uint8_t s_oc_anim;
static uint8_t s_oc_bc;
/* Cleared by spawn/mutation sites in other banks (loader, trio morph);
 * WRAM is bank-independent so they write it directly. */
uint8_t g_oam_tilecache_valid;

/* Compute the OAM tile/prop/position for every active non-boss actor (from
 * its SPRITE_KIND_* and sub-tile position) and write it straight into shadow
 * OAM; static (non-hostile) actors with sprite art follow in the entries
 * after the hostile slots, while ASCII-kind statics keep their background
 * glyph (see ui_draw_terrain_cell) and stay hidden here.  The castle boss is
 * drawn into the background tilemap as a 2x2 block instead.
 * Args: g_bk_ptr_a = const World * (WRAM), g_bk_byte_a = castle flag,
 * g_bk_byte_b = anim_step.  Inactive and SPRITE_KIND_BOSS actors get their
 * OAM entries hidden (y=0).
 *
 * OAM layout: a running cursor starts at OAM_SLOT_ACTOR0 and advances by
 * the actor's sprite size (1 for single-tile actors, w*h for a SPRITE_KIND
 * _ENEMY grid like the 2x2 boss).  When every hostile is 1x1 the cursor
 * reproduces the historic fixed layout exactly (statics at
 * OAM_SLOT_ACTOR0 + MAX_WORLD_ACTORS). */
void ui_actors_sprites_banked(void)
{
    const World *w = (const World *)g_bk_ptr_a;
    uint8_t castle = g_bk_byte_a;
    uint8_t anim = g_bk_byte_b;
    uint8_t slot;
    uint8_t i;
    uint8_t oam_slot = OAM_SLOT_ACTOR0;  /* running OAM entry cursor */
    uint8_t mark_slot = MARK_OAM_BASE;   /* fixed HUD-marker entries */
    uint8_t fresh;

    if (!w) return;
    /* Recompute-all frame: first run, anim/reveal flip, or a spawn-site
     * invalidation (see cache note above).  One full pass every ~16
     * frames; every other frame reuses the stored resolve. */
    fresh = (uint8_t)(!g_oam_tilecache_valid ||
                      anim != s_oc_anim || g_bk_byte_c != s_oc_bc);
    for (slot = 0; slot < MAX_WORLD_ACTORS; slot++) {
        const WorldActorRuntime *a = &w->actors[slot];
        uint8_t tile = 0;
        uint8_t prop = 0;
        uint8_t px, py;
        uint8_t gw = 1;
        uint8_t gh = 1;
        uint8_t gx, gy;

        if (a->active) {
            if (!fresh) {
                /* Cache hit: resolve inputs unchanged -- reuse the
                 * stored tile/prop/size (positions still recomputed
                 * below every frame, so OAM never goes stale). */
                tile = s_oc_tile[slot];
                prop = s_oc_prop[slot];
                gw = s_oc_gw[slot];
                gh = s_oc_gh[slot];
            } else {
                tile = sprite_tile_for((uint8_t)a->sprite_kind, a->visual,
                                       anim, a->ow_type, &prop, a->ai_type);
                /* Multi-tile shared enemy sprite: replace the single tile with the
         * grid base + palette and write w*h OAM entries.  The blob is
         * frame-major: the frame offset is anim*cell_count.  Gated on
         * active like sprite_tile_for above: the loader clears only the
         * active flag, so an inactive slot keeps its previous map's kind
         * and ow_type -- without this gate a stale multi-tile ENEMY kind
         * resurrects its old sprite (visible boss ghost after restart)
         * and the single-hide below only covers the first of its w*h
         * entries.  (gw/gh arrive as 1 from the declaration; the branch
         * below only widens them for multi-tile enemies.) */
        if (a->active &&
            (int)a->sprite_kind == SPRITE_KIND_ENEMY &&
            a->ow_type < g_enemy_type_count) {
            const EnemyTypeDef *t = g_enemy_types[a->ow_type];
            if (t->ow_tile != 0xFF && (t->ow_w > 1 || t->ow_h > 1)) {
                uint8_t ccount;
                gw = t->ow_w;
                gh = t->ow_h;
                tile = t->ow_tile;
                prop = t->ow_palette;
                /* cell_count = gw*gh without mult (w,h <= 2) */
                ccount = (gh == 2) ? (gw == 2 ? 4 : 2) : gw;
                if (t->ow_frames > 1 && anim) {
                    tile = (uint8_t)(tile + ccount);
                }
            }
        }
            /* Store the fresh resolve (runs for every recompute,
             * including 1x1 actors that skip the branch above). */
            s_oc_tile[slot] = tile;
            s_oc_prop[slot] = prop;
            s_oc_gw[slot] = gw;
            s_oc_gh[slot] = gh;
            }
        }
        if (tile) {
            if (!a->move_state) {
                px = (uint8_t)((uint8_t)(a->x << 3) - w->camera_px_x);
                py = (uint8_t)((uint8_t)(a->y << 3) - w->camera_px_y);
            } else {
                px = (uint8_t)(spr_axis_px(a, 0) - w->camera_px_x);
                py = (uint8_t)(spr_axis_px(a, 1) - w->camera_px_y);
            }
            if ((int)a->sprite_kind != SPRITE_KIND_BOSS) {
                if (gw == 1 && gh == 1) {
                    volatile uint8_t *e = (volatile uint8_t *)(SHADOW_OAM_BASE +
                                                               ((uint16_t)oam_slot << 2));
                    /* Physical rows 0..16 only: row 17 (py 136..143) is
                     * the Window status-bar HUD, so tile-aligned actors on
                     * hidden rows are clipped (mid-step sprites at 129..135
                     * can still overlap the bar by up to 7px without LYC). */
                    if (px < 160 && py < 136) {
                        e[0] = (uint8_t)(py + 16);
                        e[1] = (uint8_t)(px + 8);
                        e[2] = tile;
                        e[3] = prop;
                    } else {
                        e[0] = 0;
                    }
                    oam_slot = (uint8_t)(oam_slot + 1);
                } else {
                    uint8_t row = 0;
                    for (gy = 0; gy < gh; gy++) {
                        uint8_t col = 0;
                        for (gx = 0; gx < gw; gx++) {
                            volatile uint8_t *e = (volatile uint8_t *)(SHADOW_OAM_BASE +
                                                                       ((uint16_t)(oam_slot + row + col) << 2));
                            uint8_t tx = (uint8_t)(px + (gx << 3));
                            uint8_t ty = (uint8_t)(py + (gy << 3));
                            /* Per-cell clip against the HUD row (see above):
                             * a partially covered multi-cell actor keeps
                             * its visible cells. */
                            if (tx < 160 && ty < 136) {
                                e[0] = (uint8_t)(ty + 16);
                                e[1] = (uint8_t)(tx + 8);
                                e[2] = (uint8_t)(tile + row + col);
                                e[3] = prop;
                            } else {
                                e[0] = 0;
                            }
                            col = (uint8_t)(col + 1);
                        }
                        row = (uint8_t)(row + gw);
                    }
                    /* w*h entries (no mult: w,h <= 2) */
                    oam_slot = (uint8_t)(oam_slot + (gh == 2 ? (gw == 2 ? 4 : 2) : gw));
                }
                /* HUD marker ("?" quest / "!" pursuer) above this actor. */
                if (g_actor_marks[slot]) {
                    mark_draw(px, py, g_actor_marks[slot], &mark_slot);
                }
                continue;
            }
        }
        {
            volatile uint8_t *e = (volatile uint8_t *)(SHADOW_OAM_BASE +
                                                       ((uint16_t)oam_slot << 2));
            e[0] = 0;  /* hidden */
        }
        oam_slot = (uint8_t)(oam_slot + (gh == 2 ? (gw == 2 ? 4 : 2) : gw));
    }
    if (fresh) {
        /* Latch the key the stored resolve was computed under. */
        s_oc_anim = anim;
        s_oc_bc = g_bk_byte_c;
        g_oam_tilecache_valid = 1;
    }
    if (g_static_actor_count == 0 || g_static_actor_count > MAX_STATIC_ACTORS) {
        volatile uint8_t *e = (volatile uint8_t *)(SHADOW_OAM_BASE + ((uint16_t)oam_slot << 2));
        for (i = 0; i < MAX_STATIC_ACTORS && (uint8_t)(oam_slot + i) <= OAM_STATIC_LAST; i++) {
            *e = 0;
            e += 4;
        }
    } else {
        for (i = 0; i < MAX_STATIC_ACTORS && (uint8_t)(oam_slot + i) <= OAM_STATIC_LAST; i++) {
            const StaticActorDefinition *d;
            volatile uint8_t *e = (volatile uint8_t *)(SHADOW_OAM_BASE +
                                                       ((uint16_t)(oam_slot + i) << 2));
            uint8_t tile;
            uint8_t prop;
            uint8_t px, py;
            if (i >= g_static_actor_count) {
                e[0] = 0;
                continue;
            }
            if (fresh) {
                d = &g_static_actors[i];
                if (d->sprite_kind == SPRITE_KIND_ASCII ||
                    d->sprite_kind == SPRITE_KIND_BOSS ||
                    d->sprite_kind == SPRITE_KIND_TILE) {
                    s_oc_static_tile[i] = 0;
                    s_oc_static_prop[i] = 0;
                } else {
                    prop = 0;
                    tile = sprite_tile_for((uint8_t)d->sprite_kind, d->visual,
                                           anim, d->ow_type, &prop, 0);
                    s_oc_static_tile[i] = tile;
                    s_oc_static_prop[i] = prop;
                }
            }
            tile = s_oc_static_tile[i];
            if (!tile) {
                e[0] = 0;
                continue;
            }
            prop = s_oc_static_prop[i];
            d = &g_static_actors[i];
            if (d->sprite_kind == SPRITE_KIND_CHEST) {
                g_bk_byte_b = d->x;
                g_bk_byte_c = d->y;
                if (chest_is_open_banked()) {
                    tile = (uint8_t)(tile + 1);
                }
            }
            px = (uint8_t)((uint8_t)(d->x << 3) - w->camera_px_x);
            py = (uint8_t)((uint8_t)(d->y << 3) - w->camera_px_y);
            /* Same HUD-row clip as the hostile pass above. */
            if (px < 160 && py < 136) {
                e[0] = (uint8_t)(py + 16);
                e[1] = (uint8_t)(px + 8);
                e[2] = tile;
                e[3] = prop;
                if (g_static_marks[i]) {
                    mark_draw(px, py, g_static_marks[i], &mark_slot);
                }
                continue;
            }
            e[0] = 0;  /* hidden */
        }
    }
    /* Hide unused marker slots so a disappearing "?" / "!" never leaves
     * a stale sprite from an earlier frame (mark_draw only consumes
     * slots for live markers). */
    while (mark_slot <= MARK_OAM_LAST) {
        ((volatile uint8_t *)(0xC000u + ((uint16_t)mark_slot << 2)))[0] = 0;
        ((volatile uint8_t *)(0xC000u + ((uint16_t)mark_slot << 2)))[2] = 0;
        mark_slot++;
    }
    /* Overworld party follower (rescued smuggler wizard buddy, OAM slot 0,
     * npc_smuggler_wizard sprite = g_enemy_types[8]): smoothly trails
     * 1 tile behind the hero while RESCUED && !DONE; once DONE, stands
     * reunited beside the Old Wizard at (4,13) on MAP_ACT2_PORT_TOWN_DOCKS. */
    {
        static uint8_t s_flw_active;
        static uint8_t s_flw_map;
        static uint8_t s_flw_hx;
        static uint8_t s_flw_hy;
        static uint8_t s_flw_x;
        static uint8_t s_flw_y;
        volatile uint8_t *fe = (volatile uint8_t *)SHADOW_OAM_BASE;
        uint8_t rescued = (uint8_t)(g_game.state.flags.bytes[(STORY_FLAG_ID_SMUGGLER_RESCUED - 1) >> 3] &
                                    (uint8_t)(1u << ((STORY_FLAG_ID_SMUGGLER_RESCUED - 1) & 7)));
        uint8_t done = (uint8_t)(g_game.state.flags.bytes[(STORY_FLAG_ID_SMUGGLER_DONE - 1) >> 3] &
                                 (uint8_t)(1u << ((STORY_FLAG_ID_SMUGGLER_DONE - 1) & 7)));
        const EnemyTypeDef *mt = (8u < g_enemy_type_count) ? g_enemy_types[8] : 0;
        if (done) {
            s_flw_active = 0;
            if (w->map_id == MAP_ACT2_PORT_TOWN_DOCKS && mt && mt->ow_tile != 0xFF) {
                uint8_t fx = (uint8_t)((uint8_t)(4u << 3) - w->camera_px_x);
                uint8_t fy = (uint8_t)((uint8_t)(13u << 3) - w->camera_px_y);
                if (fx < 160 && fy < 136) {
                    fe[0] = (uint8_t)(fy + 16);
                    fe[1] = (uint8_t)(fx + 8);
                    fe[2] = mt->ow_tile;
                    fe[3] = mt->ow_palette;
                } else {
                    fe[0] = 0;
                }
            } else {
                fe[0] = 0;
            }
        } else if (!rescued || !mt || mt->ow_tile == 0xFF) {
            s_flw_active = 0;
            fe[0] = 0;
        } else {
            uint8_t fx;
            uint8_t fy;
            uint8_t flw_tile = mt->ow_tile;
            if (!s_flw_active || s_flw_map != (uint8_t)w->map_id) {
                s_flw_active = 1;
                s_flw_map = (uint8_t)w->map_id;
                s_flw_hx = w->player.position.x;
                s_flw_hy = w->player.position.y;
                if (w->map_id == MAP_ACT2_PORT_KOBOLD_CAMP &&
                    s_flw_hx <= 5 && s_flw_hy <= 4) {
                    s_flw_x = 4;
                    s_flw_y = 3;
                } else {
                    s_flw_x = s_flw_hx;
                    s_flw_y = s_flw_hy;
                }
            } else if (w->player.position.x != s_flw_hx ||
                       w->player.position.y != s_flw_hy) {
                s_flw_x = s_flw_hx;
                s_flw_y = s_flw_hy;
                s_flw_hx = w->player.position.x;
                s_flw_hy = w->player.position.y;
            }
            if (s_flw_x == s_flw_hx && s_flw_y == s_flw_hy && !w->move_state) {
                fe[0] = 0;
            } else {
                fx = (uint8_t)(s_flw_x << 3);
                fy = (uint8_t)(s_flw_y << 3);
                if (w->move_state == MOVE_STATE_MOVING &&
                    w->move_outcome == MOVE_OUTCOME_NORMAL) {
                    if (s_flw_hx > s_flw_x) fx = (uint8_t)(fx + w->move_progress);
                    else if (s_flw_hx < s_flw_x) fx = (uint8_t)(fx - w->move_progress);
                    if (s_flw_hy > s_flw_y) fy = (uint8_t)(fy + w->move_progress);
                    else if (s_flw_hy < s_flw_y) fy = (uint8_t)(fy - w->move_progress);
                    if ((s_flw_hx != s_flw_x || s_flw_hy != s_flw_y) && anim) {
                        flw_tile = WIZARD_WALK_SPRITE_TILE_ID;
                    }
                }
                fx = (uint8_t)(fx - w->camera_px_x);
                fy = (uint8_t)(fy - w->camera_px_y);
                if (fx < 160 && fy < 136) {
                    fe[0] = (uint8_t)(fy + 16);
                    fe[1] = (uint8_t)(fx + 8);
                    fe[2] = flw_tile;
                    fe[3] = mt->ow_palette;
                } else {
                    fe[0] = 0;
                }
            }
        }
    }
    /* Castle boss is drawn directly into the background tilemap as a 2x2
     * block (castle tile indexes 7,8,16,17), not an OAM sprite. */
    if (castle) {
        for (slot = 0; slot < MAX_WORLD_ACTORS; slot++) {
            const WorldActorRuntime *a = &w->actors[slot];
            uint8_t ox, oy;
            if (!a->active) continue;
            if ((int)a->sprite_kind != SPRITE_KIND_BOSS) continue;
            ox = a->x;
            oy = a->y;
            {
                uint16_t r0 = (uint16_t)(oy & 31) << 5;
                uint16_t r1 = (uint16_t)((oy + 1) & 31) << 5;
                uint8_t c0 = (uint8_t)(ox & 31);
                uint8_t c1 = (uint8_t)((ox + 1) & 31);
                boss_vram_cell((uint16_t)(r0 + c0), (uint8_t)(RPG_TILE_BASE_WORLD + 7));
                boss_vram_cell((uint16_t)(r0 + c1), (uint8_t)(RPG_TILE_BASE_WORLD + 8));
                boss_vram_cell((uint16_t)(r1 + c0), (uint8_t)(RPG_TILE_BASE_WORLD + 16));
                boss_vram_cell((uint16_t)(r1 + c1), (uint8_t)(RPG_TILE_BASE_WORLD + 17));
#ifdef DEBUG_BUILD
                {
                    uint8_t sx = (uint8_t)(ox - w->scroll_x);
                    uint8_t sy = (uint8_t)(oy - w->scroll_y);
                    if (sx < (uint8_t)(WORLD_VIEW_W - 1) && sy < WORLD_VIEW_H) {
                        g_ui_screen_buf[sy][sx] = (char)a->visual;
                        g_ui_screen_buf[sy][sx + 1] = (char)a->visual;
                        if ((uint8_t)(sy + 1) < WORLD_VIEW_H) {
                            g_ui_screen_buf[sy + 1][sx] = (char)a->visual;
                            g_ui_screen_buf[sy + 1][sx + 1] = (char)a->visual;
                        }
                    }
                }
#endif
            }
            break;
        }
    }
}
