#pragma bank 14

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "gfx/rpg_tile_lookup.h"

/* 64 Cryo mini-dungeon tiles (1024 bytes) in 8x8 sheet scan order.
 * Lives in bank 14 because bank 5 is full in debug and release. */
const uint8_t g_tileset_dungeon[1024] = {
#include "gfx/rpg_cryos_dungeon_tiles.inc"
};

void ui_load_dungeon_tileset_banked(void)
{
    const uint8_t *src = g_tileset_dungeon;
    volatile uint8_t *dst = (volatile uint8_t *)(0x8000u + ((uint16_t)RPG_TILE_BASE_WORLD << 4));
    uint16_t n = 1024u;
    uint8_t val;

    VBK_REG = 0;
    while (n--) {
        val = *src++;
        BANKED_VRAM_WRITE(dst, val);
        dst++;
    }
}
