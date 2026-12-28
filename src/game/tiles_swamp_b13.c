#pragma bank 13

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "gfx/rpg_tile_lookup.h"
#include "ui/ui.h"

/* 60 Swamp tiles (960 bytes) in 20x3 sheet scan order (slot == scan
 * index, VRAM slots 0..59).  Lives in bank 13 next to the port-city sheet
 * (bank 10, home of the dungeon sheet, is full).  Artist palette set
 * (swamp1/swamp2, assets/palette.txt). */
const uint8_t g_tileset_swamp[960] = {
#include "gfx/rpg_swamp_tiles.inc"
};

/* Swamp value->VRAM-slot table.  Every TILE_SWAMP_* alias reuses a live
 * (walkable, glyph) donor value in the shared 8..131 g_tile_slot_wram
 * window (indexed t - 8, like the dungeon/port tables), so the renderer's
 * existing slot-table branch maps swamp values without a high-window
 * extra.  Unrepresented entries stay 0; no swamp map can contain them. */
static const uint8_t s_swamp_slot_b13[124] = {
    0, 1, 2, 3, 4, 5, 6, 7,
    8, 9, 10, 11, 0, 0, 0, 0,
    12, 13, 14, 15, 16, 0, 0, 0,
    0, 20, 21, 22, 0, 0, 0, 0,
    0, 23, 24, 27, 28, 0, 0, 29,
    25, 30, 31, 32, 33, 34, 35, 36,
    37, 38, 39, 40, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 17, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 18, 0,
    0, 0, 0, 0, 0, 0, 19, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 26, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0,
};

void ui_load_swamp_tileset_banked(void)
{
    const uint8_t *src = g_tileset_swamp;
    volatile uint8_t *dst = (volatile uint8_t *)(0x8000u + ((uint16_t)RPG_TILE_BASE_WORLD << 4));
    uint16_t n = 960u;
    uint8_t val;
    uint8_t i;

    for (i = 0; i < 124; i++) {
        g_tile_slot_wram[i] = s_swamp_slot_b13[i];
    }
    VBK_REG = 0;
    while (n--) {
        val = *src++;
        BANKED_VRAM_WRITE(dst, val);
        dst++;
    }
}
