#pragma bank 13

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "gfx/rpg_tile_lookup.h"
#include "ui/ui.h"

/* 96 Port City tiles (1536 bytes) in 16x6 composed sheet scan order
 * (slot == scan index, VRAM slots 0..95; composed from the artist's 16x5
 * source by tools/compose_port_city_sheet.py).  Slots 80..83 are reserved
 * ground spares because VRAM 208..211 time-share with UI_TILE_STATUS_*.
 * Lives in bank 13 (bank 10, home of the dungeon sheet, is full in all
 * three ROMs).  Artist palette set (portcity1-7, assets/palette.txt). */
const uint8_t g_tileset_port_city[1536] = {
#include "gfx/rpg_port_city_tiles.inc"
};

/* Port City value->VRAM-slot tables.  TileType aliases scatter across two
 * donor windows (19 walkable-dot values are all spent, so sand/puddle
 * deck-edge defs alias walkable-comma donors): the main 124-entry table
 * covers values 8..131 (indexed t - 8, shared-buffer layout like the
 * dungeon table) and g_port_slot_hi covers 144..155 + 208..211.  Values
 * outside all windows share the dungeon branch default (slot 37, void
 * art); no map of this tileset can contain them, so it never renders. */
static const uint8_t s_port_slot_b13[124] = {
    4, 6, 17, 18, 19, 22, 23, 25,
    27, 29, 31, 32, 0, 0, 0, 0,
    33, 34, 35, 36, 37, 3, 7, 12,
    13, 38, 39, 40, 0, 0, 0, 0,
    8, 41, 45, 46, 47, 9, 0, 48,
    0, 49, 50, 51, 52, 53, 54, 55,
    56, 57, 58, 59, 60, 61, 62, 63,
    64, 65, 66, 67, 68, 69, 0, 70,
    71, 0, 0, 0, 75, 76, 14, 15,
    16, 30, 0, 0, 0, 84, 5, 85,
    86, 87, 88, 89, 90, 0, 10, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 11, 1, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 2, 74, 0, 0, 20,
    28, 0, 0, 21,
};

static const uint8_t s_port_hi_b13[16] = {
    26, 72, 0, 0, 0, 0, 0, 0, 0, 73, 0, 0, 24, 42, 43, 44,
};

void ui_load_port_city_tileset_banked(void)
{
    const uint8_t *src = g_tileset_port_city;
    volatile uint8_t *dst = (volatile uint8_t *)(0x8000u + ((uint16_t)RPG_TILE_BASE_WORLD << 4));
    uint16_t n = 1536u;
    uint8_t val;
    uint8_t i;

    for (i = 0; i < 124; i++) {
        g_tile_slot_wram[i] = s_port_slot_b13[i];
    }
    for (i = 0; i < 16; i++) {
        g_port_slot_hi[i] = s_port_hi_b13[i];
    }
    VBK_REG = 0;
    while (n--) {
        val = *src++;
        BANKED_VRAM_WRITE(dst, val);
        dst++;
    }
}
