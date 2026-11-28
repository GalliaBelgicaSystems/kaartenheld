#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "world/world.h"

/* Journey screen (travel-demo ROM only).  The paint lives in the bank-13
 * body (travel_paint_banked.c: the fixed bank cannot host it, AGENTS.md
 * 52.18); the chrome tiles live in bank 14 next to the journey tables
 * (bank 13 is full).  This TU keeps only the thin dispatch (chrome
 * first, then paint: two sequential trampoline calls, never nested),
 * first-entry CRAM reset, and render-cache validation (same contract
 * as the shop/item screens). */

void travel_paint_banked(void);
void travel_chrome_load_banked(void);

void travel_screen_update(Game *g)
{
    travel_update(g);
}

void travel_screen_render(Game *g)
{
    RenderCache *rc;
    uint8_t same_screen;
    uint8_t view;
    if (!g) return;
    rc = &g->render_cache;
    if (rc->valid && rc->prev_screen == SCREEN_JOURNEY) return;
    same_screen = (uint8_t)(rc->prev_screen == SCREEN_JOURNEY);
    if (!same_screen) {
        /* Journey CRAM set (travel1-4 chrome + text + heart slots): clear
         * any world/battle tint before painting the journey UI (mirrors
         * the shop/item screens). */
        ui_set_cram_palette(WORLD_TILESET_TRAVEL);
        /* Chrome tiles (bank 14) before the bank-13 paint: the paint
         * stamps chrome ids immediately, so the bytes must already be
         * in VRAM (same order as the old single-dispatch paint did). */
        g_bk_call_bank = 14;
        g_bk_call_target = (uint16_t)&travel_chrome_load_banked;
        banked_call_run();
        /* Hero OAM frames (96-99): mid-journey battles stream AP pips /
         * rider icons over them and nothing on the journey screen puts
         * them back (the overworld restore only runs on overworld
         * entry). Re-run the overworld-entry restore here so the
         * progress marker below shows the real hero after every battle
         * return (BATTLE -> JOURNEY is always !same_screen). */
        ui_restore_ow_oam();
    }
    /* View first (its dispatch clobbers staging): only after it
     * returns is the paint dispatch staged, with no calls before
     * banked_call_run. */
    view = travel_view();
    g_bk_call_bank = 13;
    g_bk_call_target = (uint16_t)&travel_paint_banked;
    g_bk_byte_a = same_screen;
    /* The staged view picks the walk-vs-idle marker frame: bodies
     * cannot call fixed-bank travel_view() themselves. */
    g_bk_byte_b = view;
    banked_call_run();
    rc->valid = true;
    rc->prev_screen = SCREEN_JOURNEY;
}
