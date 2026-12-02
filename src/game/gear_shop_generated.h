/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.
 * Tier counts + per-tier prices for the bank-8 supply shop.
 * Included once (its own ROM copy); bank 11 reads the logic tables instead. */
#ifndef GEAR_SHOP_GENERATED_H
#define GEAR_SHOP_GENERATED_H

#include <stdint.h>

/* boots: CLOTH 50G, RUBBER 80G, LEATHER 120G */
#define GEAR_BOOTS_TIERS 3
static const uint8_t GEAR_BOOTS_PRICE[3] = {50, 80, 120};

/* umbrella: WOODEN 30G, CLOTH 60G, MITHRIL 100G */
#define GEAR_UMBRELLA_TIERS 3
static const uint8_t GEAR_UMBRELLA_PRICE[3] = {30, 60, 100};

/* lantern: CANDLE 30G, OIL 60G */
#define GEAR_LANTERN_TIERS 2
static const uint8_t GEAR_LANTERN_PRICE[2] = {30, 60};

#endif /* GEAR_SHOP_GENERATED_H */
