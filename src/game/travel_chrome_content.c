#include "travel.h"
#include "banked.h"

/* ── Travel chrome tile data (travel-demo ROM only, bank 14) ───────
 * assets/travel-tile.png via tools/png2gb.py --shade-map
 * assets/travel-chrome-shades.json (see Makefile gfx rule).  Lives in
 * bank 14 next to the journey tables (bank 13 is full); the fixed
 * journey dispatcher streams it before the bank-13 paint on every
 * first entry (two sequential trampoline calls from fixed code --
 * never nested, AGENTS.md 52.18).  Stamped at
 * UI_TILE_TRAVEL_CHROME_BASE + sheet index (sheet row-major =
 * assets/travel-tileset.csv order = TCHROME_* order).
 */

#pragma bank 14

const uint8_t travel_chrome_tiles[800] = {
#include "gfx/travel_chrome_tiles.inc"
};

/* One-shot streamer: LCD is off on journey first-entry (full redraw),
 * so plain writes are safe; BANKED_VRAM_WRITE keeps same-screen
 * restreams (battle->journey) safe too.  Two windows: the 40 box/floor/
 * marker/supplies/weather cells at UI_TILE_TRAVEL_CHROME_BASE (208-247)
 * plus the 10 SUPPLIES/DAYS label slices (sheet row 2) at
 * UI_TILE_TRAVEL_LABEL_BASE (198-207); then the shared scenery tile
 * pool at TP_STRIP_VRAM_BASE (128+, same bank as the tables). */
void travel_chrome_load_banked(void)
{
    uint8_t i;
    uint16_t n;
    volatile uint8_t *dst;
    const uint8_t *src;
    for (i = 0; i < UI_TILE_TRAVEL_CHROME_COUNT; i++) {
        dst = (volatile uint8_t *)(0x8000u + ((uint16_t)(UI_TILE_TRAVEL_CHROME_BASE + i) << 4));
        src = &travel_chrome_tiles[(uint16_t)i << 4];
        for (n = 0; n < 16; n++) {
            BANKED_VRAM_WRITE(dst, *src);
            dst++;
            src++;
        }
    }
    for (i = 0; i < UI_TILE_TRAVEL_LABEL_COUNT; i++) {
        dst = (volatile uint8_t *)(0x8000u + ((uint16_t)(UI_TILE_TRAVEL_LABEL_BASE + i) << 4));
        src = &travel_chrome_tiles[(uint16_t)((uint8_t)(UI_TILE_TRAVEL_CHROME_COUNT + i)) << 4];
        for (n = 0; n < 16; n++) {
            BANKED_VRAM_WRITE(dst, *src);
            dst++;
            src++;
        }
    }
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
