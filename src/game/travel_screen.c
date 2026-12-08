#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "world/world.h"

/* Journey screen (travel-demo ROM only).  Paint lives in bank 13
 * (travel_paint_banked.c) and the voyage board + buys in bank 16
 * (travel_supply_banked.c: bank 13 is at the brim); chrome tiles
 * live in bank 14 next to the journey tables; the per-frame hero
 * stride lives in bank 17 next to the other travel logic (paint only
 * reads the cached px).  All banked bodies are declared once in
 * travel.h -- never locally here (one declaration per body).  This
 * TU keeps only the thin sequential dispatches (never nested),
 * first-entry CRAM/OAM setup, and render-cache update. */

void travel_screen_update(Game *g)
{
    travel_update(g);
}

void travel_screen_render(Game *g)
{
    RenderCache *rc;
    uint8_t same_screen;
    if (!g) return;
    rc = &g->render_cache;
    same_screen = (uint8_t)(rc->prev_screen == SCREEN_JOURNEY);
    /* Stride runs every frame while travelling (bank 17), and once on
     * board/shop entry to park the hero sprite offscreen. */
    if (!same_screen || g_travel_phase > TRAVEL_PHASE_SHOP) {
        g_bk_call_bank = 17;
        g_bk_call_target = (uint16_t)&travel_hero_step_banked;
        banked_call_run();
    }
    if (rc->valid && same_screen) {
        return;
    }
    if (!same_screen) {
        ui_set_cram_palette(WORLD_TILESET_TRAVEL);
        /* Stream chrome tiles (bank 14) before bank-16 paint stamps them. */
        g_bk_call_bank = 14;
        g_bk_call_target = (uint16_t)&travel_chrome_load_banked;
        banked_call_run();
        /* Restore hero OAM frames (96-99) clobbered by battle AP/rider tiles. */
        ui_restore_ow_oam();
    }
    /* Both voyage-board/shop paint and journey paint live in bank 16
     * (sharing one copy of the tp_* primitives); preview/peek run first
     * in bank 17 (sequential dispatches, never nested). */
    if (g_travel_phase <= TRAVEL_PHASE_SHOP) {
        if (g_travel_phase == TRAVEL_PHASE_BOARD) {
            g_bk_call_bank = 17;
            g_bk_call_target = (uint16_t)&travel_plan_preview_banked;
            banked_call_run();
        }
        g_bk_call_bank = 16;
        g_bk_call_target = (uint16_t)&travel_plan_paint_banked;
        g_bk_byte_a = same_screen;
        banked_call_run();
    } else {
        /* Peek the 4-day weather forecast (bank 17) before the bank-16
         * paint reads it (sequential dispatches, never nested). */
        g_bk_call_bank = 17;
        g_bk_call_target = (uint16_t)&travel_wx_peek_banked;
        banked_call_run();
        g_bk_call_bank = 16;
        g_bk_call_target = (uint16_t)&travel_paint_banked;
        g_bk_byte_a = same_screen;
        banked_call_run();
    }
    rc->valid = true;
    rc->prev_screen = SCREEN_JOURNEY;
}
