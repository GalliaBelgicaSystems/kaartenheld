#pragma bank 14

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "travel.h"

/* ── Journey art loader (travel-demo ROM only, bank 14) ────────────
 * Streams the bank-14 tile pool to VRAM and copies the current route's
 * strip into the paint body's WRAM mirror.  Same-bank direct reads, so
 * no banked_copy dance: banked bodies cannot banked_copy (it restores
 * home bank 1 mid-body, unmapping the caller), and fixed-bank _CODE is
 * too full to host the staging loop.  Dispatched from fixed code
 * (travel_screen_render) on LCD-off first entry, right after the chrome
 * stream, before the bank-13 paint body runs. */

void travel_art_load_banked(void)
{
    uint8_t n;
    uint8_t c;
    uint8_t i;
    uint8_t count;
    volatile uint8_t *dst;
    const uint8_t *src;
    const TravelArtStrip *st;

    VBK_REG = 0;
    /* Tile pool: 16 bytes per tile, straight into the strip VRAM window.
     * Per-access atomic writes (LCD-on safe either way). */
    count = travel_art_tile_count;
    src = travel_art_tiles;
    dst = (volatile uint8_t *)(0x8000u + ((uint16_t)TP_STRIP_VRAM_BASE << 4));
    for (n = 0; n < count; n++) {
        for (c = 0; c < 16; c++) {
            BANKED_VRAM_WRITE(dst, *src);
            dst++;
            src++;
        }
    }
    /* Current strip mirror (pointer-bump avoids variable struct-stride
     * multiplies; no * / % anywhere on this path, AGENTS.md 52.18). */
    count = travel_art_strip_count;
    g_travel_strip_n = count;
    if (g_travel_route >= count) return;
    st = travel_art_strips;
    for (n = 0; n < g_travel_route; n++) {
        st++;
    }
    dst = (volatile uint8_t *)&g_travel_strip;
    src = (const uint8_t *)st;
    for (i = 0; i < (uint8_t)sizeof(TravelArtStrip); i++) {
        *dst++ = *src++;
    }
}
