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
    /* Stride runs before every paint (bank 17 has room; bank 13 is at
     * the brim): one frame-fraction of the current tick's pixel share,
     * frozen under menus.  Sequential dispatches, never nested. */
    g_bk_call_bank = 17;
    g_bk_call_target = (uint16_t)&travel_hero_step_banked;
    banked_call_run();
    if (rc->valid && rc->prev_screen == SCREEN_JOURNEY) {
        return;
    }
    same_screen = (uint8_t)(rc->prev_screen == SCREEN_JOURNEY);
    if (!same_screen) {
        ui_set_cram_palette(WORLD_TILESET_TRAVEL);
        /* Stream chrome tiles (bank 14) before bank-13 paint stamps them. */
        g_bk_call_bank = 14;
        g_bk_call_target = (uint16_t)&travel_chrome_load_banked;
        banked_call_run();
        /* Restore hero OAM frames (96-99) clobbered by battle AP/rider tiles. */
        ui_restore_ow_oam();
    }
    /* Voyage-board rows live in bank 16: the overview shows the route
     * forecast and burn preview (bank 17), while the merchant shop skips
     * the preview.  Sequential dispatches, never nested. */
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
        /* Peek the 4-day weather forecast (bank 17) before the bank-13
         * paint reads it (sequential dispatches, never nested). */
        g_bk_call_bank = 17;
        g_bk_call_target = (uint16_t)&travel_wx_peek_banked;
        banked_call_run();
        g_bk_call_bank = 13;
        g_bk_call_target = (uint16_t)&travel_paint_banked;
        g_bk_byte_a = same_screen;
        banked_call_run();
    }
    rc->valid = true;
    rc->prev_screen = SCREEN_JOURNEY;
}
