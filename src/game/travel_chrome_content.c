#include "travel.h"
#include "banked.h"

/* ── Travel scenery-strip streamer (travel-demo ROM only, bank 14) ─
 * Streams the shared journey scenery tile pool (travel_art_tiles,
 * bank 14) to TP_STRIP_VRAM_BASE (128+) and stages per-route strip
 * cells/pals/ramps into WRAM.  The 84-tile chrome sheet + board
 * arrow/START glyphs live in bank 16 (travel_paint_banked.c) so
 * bank 14 keeps comfortable headroom next to the journey tables.
 */

#pragma bank 14

/* One-shot scenery tile streamer: LCD is off on journey first-entry
 * (full redraw), and BANKED_VRAM_WRITE keeps same-screen restreams
 * (battle->journey) safe too. */
void travel_chrome_load_banked(void)
{
    uint8_t i;
    uint16_t n;
    volatile uint8_t *dst;
    const uint8_t *src;
    dst = (volatile uint8_t *)(0x8000u + ((uint16_t)TP_STRIP_VRAM_BASE << 4));
    src = travel_art_tiles;
    for (i = 0; i < travel_art_tile_count; i++) {
        for (n = 0; n < 16; n++) {
            BANKED_VRAM_WRITE(dst, *src);
            dst++;
            src++;
        }
    }
}

/* Stage the active route's scenery strip cells/pals/ramps from bank 14
 * into WRAM (in: g_bk_byte_a = route index).  Keeps strip-staging loops
 * out of the fixed bank (AGENTS.md 52.18). */
void travel_stage_strip_banked(void)
{
    uint8_t route;
    uint8_t i;
    const uint8_t *src;
    route = g_bk_byte_a;
    if (route >= travel_art_strip_count) {
        g_travel_strip_valid = 0;
        return;
    }
    src = (const uint8_t *)&travel_art_strips[0];
    for (i = 0; i < route; i++) {
        src = &src[sizeof(TravelArtStrip)];
    }
    src = &src[2];
    for (i = 0; i < 32; i++) g_travel_strip_cells[i] = *src++;
    for (i = 0; i < 32; i++) g_travel_strip_pals[i] = *src++;
    for (i = 0; i < 24; i++) g_travel_strip_ramps[i] = *src++;
    g_travel_strip_valid = 1;
}
