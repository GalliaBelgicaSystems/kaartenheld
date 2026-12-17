#pragma bank 10

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "gfx/rpg_tile_lookup.h"
#include "ui/ui.h"

/* 64 Zelda 1 Eagle-dungeon tiles (1024 bytes) in 8x8 sheet scan order.
 * Lives in bank 10 because bank 5 is full and bank 14 is full in travel-demo. */
const uint8_t g_tileset_dungeon[1024] = {
#include "gfx/rpg_cryos_dungeon_tiles.inc"
};

static const uint8_t s_dungeon_slot_b10[124] = {
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 52, 52, 52, 52,
    12, 13, 14, 15, 16, 47, 52, 52, 52, 17, 18, 19, 52, 52, 52, 52,
    52, 20, 21, 22, 24, 52, 52, 25, 52, 26, 27, 28, 29, 30, 31, 32,
    33, 34, 35, 36, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 39, 58,
    59, 60, 61, 52, 52, 52, 52, 52, 52, 52, 52, 52, 52, 52, 40, 52,
    52, 52, 52, 52, 52, 52, 41, 52, 52, 52, 52, 52, 52, 52, 52, 52,
    52, 52, 52, 52, 42, 43, 52, 52, 52, 52, 52, 52, 52, 52, 52, 52,
    52, 52, 52, 37, 38, 52, 52, 44, 52, 52, 52, 45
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
