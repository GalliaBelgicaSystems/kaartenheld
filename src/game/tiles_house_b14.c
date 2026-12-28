#ifdef TRAVEL_DEMO
#pragma bank 16
#else
#pragma bank 14
#endif

#include <stdint.h>
#include <gb/gb.h>
#include "banked.h"
#include "gfx/rpg_tile_lookup.h"
#include "ui/ui.h"

/* 48 House interior tiles (768 bytes) in 16x3 sheet scan order (slot ==
 * scan index, VRAM slots 0..47).  Lives in bank 14 (bank 13 is full with
 * port-city + swamp).  Artist palette set (house1/4/8/7/2/12/5). */
const uint8_t g_tileset_house[768] = {
#include "gfx/rpg_house_tiles.inc"
};

/* House value->VRAM-slot table (44 donors in 8..131, indexed t - 8). */
static const uint8_t s_house_slot_b14[124] = {
     0,  1,  4,  5,  8,  9, 10, 11,
    13, 14, 15, 16,  0,  0,  0,  0,
    17, 18, 19, 20, 21, 33, 34, 35,
    36, 22, 23, 29,  0,  0,  0,  0,
     0, 30, 31, 38, 41,  0,  0, 42,
    39, 43, 44, 45, 46, 47,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  2,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  3,  0,
     0,  0,  0,  0,  0,  0,  6,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  7, 12,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0, 24, 25,  0,  0, 26,
     0,  0,  0, 27,
};

/* House high-donor slot table (4 walkable donors in 144..145 + 208..209). */
static const uint8_t s_house_hi_b14[16] = {
    28, 32,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0, 37, 40,  0,  0,
};

void ui_load_house_tileset_banked(void)
{
    const uint8_t *src = g_tileset_house;
    volatile uint8_t *dst = (volatile uint8_t *)(0x8000u + ((uint16_t)RPG_TILE_BASE_WORLD << 4));
    uint16_t n = 768u;
    uint8_t val;
    uint8_t i;

    for (i = 0; i < 124; i++) {
        g_tile_slot_wram[i] = s_house_slot_b14[i];
    }
    for (i = 0; i < 16; i++) {
        g_port_slot_hi[i] = s_house_hi_b14[i];
    }
    VBK_REG = 0;
    while (n--) {
        val = *src++;
        BANKED_VRAM_WRITE(dst, val);
        dst++;
    }
}
