#pragma bank 10

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "gfx/rpg_tile_lookup.h"
#include "ui/ui.h"

/* 64 Cryo mini-dungeon tiles (1024 bytes) in 8x8 sheet scan order.
 * Lives in bank 10 because bank 5 is full and bank 14 is full in travel-demo. */
const uint8_t g_tileset_dungeon[1024] = {
#include "gfx/rpg_cryos_dungeon_tiles.inc"
};

static const uint8_t s_dungeon_slot_b10[124] = {
    0, 1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 16, 37, 37, 37, 37,
    17, 18, 19, 20, 21, 37, 37, 37, 37, 24, 25, 26, 37, 37, 37, 37,
    6, 27, 28, 32, 33, 7, 14, 34, 37, 36, 40, 41, 42, 44, 48, 49,
    50, 51, 52, 56, 57, 59, 60, 61, 37, 37, 37, 37, 37, 37, 9, 37,
    37, 37, 37, 37, 37, 37, 37, 37, 37, 37, 37, 37, 37, 37, 29, 37,
    37, 37, 37, 37, 37, 37, 30, 37, 37, 37, 37, 37, 37, 37, 37, 37,
    37, 37, 37, 37, 31, 35, 37, 37, 37, 37, 37, 37, 37, 37, 37, 37,
    37, 37, 37, 37, 38, 15, 22, 39, 37, 37, 37, 45
};

void ui_load_dungeon_tileset_banked(void)
{
    const uint8_t *src = g_tileset_dungeon;
    volatile uint8_t *dst = (volatile uint8_t *)(0x8000u + ((uint16_t)RPG_TILE_BASE_WORLD << 4));
    uint16_t n = 1024u;
    uint8_t val;
    uint8_t i;

    for (i = 0; i < 124; i++) {
        g_tile_slot_wram[i] = s_dungeon_slot_b10[i];
    }
    VBK_REG = 0;
    while (n--) {
        val = *src++;
        BANKED_VRAM_WRITE(dst, val);
        dst++;
    }
}
