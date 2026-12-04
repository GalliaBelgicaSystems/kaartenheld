#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "world/world.h"

/* Journey screen (travel-demo ROM only).  Paint lives in bank 13
 * (travel_paint_banked.c); chrome tiles live in bank 14 next to the
 * journey tables.  This TU keeps only the thin sequential dispatches
 * (never nested), first-entry CRAM/OAM setup, and render-cache update. */

void travel_paint_banked(void);
void travel_hero_step_banked(void);
void travel_chrome_load_banked(void);
void travel_wx_peek_banked(void);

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
    if (rc->valid && rc->prev_screen == SCREEN_JOURNEY) {
        g_bk_call_bank = 13;
        g_bk_call_target = (uint16_t)&travel_hero_step_banked;
        banked_call_run();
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
    /* Peek the 4-day weather forecast (bank 15) before the bank-13
     * paint reads it (sequential dispatches, never nested). */
    g_bk_call_bank = 15;
    g_bk_call_target = (uint16_t)&travel_wx_peek_banked;
    banked_call_run();
    g_bk_call_bank = 13;
    g_bk_call_target = (uint16_t)&travel_paint_banked;
    g_bk_byte_a = same_screen;
    banked_call_run();
    rc->valid = true;
    rc->prev_screen = SCREEN_JOURNEY;
}
